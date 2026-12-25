"""Choose the models that fit the settings, load them and connect them into a pipeline."""

from __future__ import annotations

import sys
import threading
from collections.abc import Callable
from concurrent.futures import Future, wait
from pathlib import Path

from subglass.asr.base import ASRProvider
from subglass.asr.faster_whisper import FasterWhisperProvider
from subglass.asr.parakeet import ParakeetProvider
from subglass.asr.stabilizer import AsrStabilizer
from subglass.asr.topics import topic_hint, topic_terms
from subglass.audio.capture import CaptureThread
from subglass.config.loader import asset_path, data_dir
from subglass.config.models_store import (
    PARAKEET,
    PARAKEET_EN,
    SILERO,
    ModelMissingError,
    ModelsStore,
    Profile,
    asr_model_ids,
    heard_languages,
    required_models,
    translation_model,
    translation_models,
)
from subglass.config.schema import SPOKEN, SubGlassConfig, VadConfig
from subglass.contracts.models import HealthCallback, PipelineHealthEvent
from subglass.glossary.loader import GlossaryRepository, LocalJsonGlossaryRepository
from subglass.mt.base import IdentityTranslationProvider, TranslationProvider
from subglass.mt.circuit_breaker import CircuitBreakerTranslationProvider
from subglass.mt.ctranslate2_local import CTranslate2Translator
from subglass.mt.service import GlossaryTranslationService
from subglass.observability.metrics import MetricsRegistry
from subglass.pipeline.orchestrator import Pipeline

FAST_CADENCE_MS = 256


def resolve_profile(requested: str) -> Profile:
    """Turn the setting `auto`, `gpu` or `cpu` into the processor that will do the work."""
    if requested != "auto":
        return "gpu" if requested == "gpu" else "cpu"
    # Only the packed program runs without `site`; the CPU build has no CUDA libraries.
    if sys.flags.no_site and not list(Path(sys.prefix).glob("cublas64*.dll")):
        return "cpu"
    import ctranslate2

    return "gpu" if ctranslate2.get_cuda_device_count() > 0 else "cpu"


def glossary_paths(config: SubGlassConfig) -> list[Path]:
    """Relative packs are looked up among the bundled assets, then in the data folder."""
    paths = []
    for pack in config.glossary.packs:
        if Path(pack).is_absolute():
            paths.append(Path(pack))
            continue
        try:
            paths.append(asset_path(pack))
        except FileNotFoundError:
            paths.append(data_dir() / pack)
    return paths


class PipelineFactory:
    """Loads models. Every method may block for seconds, so call it off the UI thread.

    It outlives the pipelines it builds and remembers the translation models that are in use, so
    a change of the recogniser or of the language does not load the same model twice.
    """

    def __init__(
        self, config: SubGlassConfig, health: HealthCallback, notice: Callable[[str], None]
    ) -> None:
        self._config = config
        self._health = health
        self._notice = notice  # shows a line such as "Downloading …: 40%"
        self._profile = resolve_profile(config.asr.profile)
        self._store = ModelsStore(offline=config.runtime.offline_mode)
        self._local: dict[str, CTranslate2Translator] = {}

    def _ensure(self, model_id: str) -> Path:
        """The folder of a checked model. Downloads it first when it is not on this computer."""
        return self._store.ensure(
            model_id,
            lambda name, done, total: self._notice(f"Downloading {name}: {done * 100 // total}%"),
        )

    def download(self) -> None:
        """Fetch everything the current settings need, so that loading cannot fail halfway."""
        for model_id in required_models(self._config, self._profile):
            self._ensure(model_id)
        self.forget_unused()

    def forget_unused(self) -> None:
        """Each translation model takes 300 to 600 MB of memory."""
        needed = required_models(self._config, self._profile)
        self._local = {name: model for name, model in self._local.items() if name in needed}

    # --- translation -----------------------------------------------------------------------

    def provider(self, target_lang: str, spoken: str = "") -> TranslationProvider:
        """The translator for speech in `spoken`, or in the main language when it is empty."""
        translation = self._config.translation
        main = "en" if translation.source_lang == "auto" else translation.source_lang
        # With automatic detection the main language is English. The others come from `others()`.
        model_id = translation_model(self._config, spoken or main, target_lang)
        if model_id is None:  # the subtitles stay in the language of the speech
            return IdentityTranslationProvider()
        local = self._local_translator(model_id)
        if translation.mt_provider == "ctranslate2" or self._config.runtime.offline_mode:
            return local
        return self._cloud_translator(local)

    def others(self, target_lang: str) -> dict[str, TranslationProvider]:
        """Providers for the other languages that may be heard besides the main one."""
        if self._config.translation.source_lang != "auto":
            return {}
        return {spoken: self.provider(target_lang, spoken) for spoken in SPOKEN if spoken != "en"}

    def _local_translator(self, model_id: str) -> CTranslate2Translator:
        """Load a translation model, or take the one that is already in memory."""
        if model_id not in self._local:
            threads = 4 if self._profile == "gpu" else 2  # on a CPU the recogniser needs the rest
            self._local[model_id] = CTranslate2Translator(self._ensure(model_id), threads)
        return self._local[model_id]

    def _cloud_translator(self, local: TranslationProvider) -> TranslationProvider:
        """The chosen cloud service. After repeated failures `local` takes over for a while."""
        from subglass.mt.cloud_api import DeepLTranslator, OpenAICompatibleTranslator

        translation = self._config.translation
        deepl = translation.mt_provider == "cloud_deepl"
        cloud = DeepLTranslator if deepl else OpenAICompatibleTranslator
        return CircuitBreakerTranslationProvider(
            cloud(translation.cloud_timeout_ms), local, self._health
        )

    def _translator(self, glossary: GlossaryRepository) -> GlossaryTranslationService:
        """The translator with the glossary around it."""
        config = self._config
        target_lang = config.translation.target_lang
        translator = GlossaryTranslationService(
            glossary,
            self.provider(target_lang),
            target_lang,
            config.glossary.lock_mode,
            self._health,
            self.others(target_lang),
        )
        translator.warmup(heard_languages(config))
        return translator

    # --- speech ----------------------------------------------------------------------------

    def _gpu_model(self, model_id: str) -> Path | None:
        """The folder of the model for the graphics card, or None if it cannot be downloaded."""
        try:
            return self._ensure(model_id)
        except ModelMissingError:
            text = "GPU model unavailable. Using CPU."
            self._health(PipelineHealthEvent("asr", "warning", "VRAM_PRESSURE_DEGRADE", text))
            return None

    def _recogniser(
        self, gpu_path: Path | None, cpu: str, glossary: GlossaryRepository
    ) -> ASRProvider:
        """Parakeet, or Whisper on the graphics card or on the processor."""
        config = self._config
        if cpu in (PARAKEET, PARAKEET_EN):
            # shortcut: it learns the terms once, a new term in the glossary waits for a restart.
            topics = topic_terms(glossary.entries().values())
            return ParakeetProvider(
                self._ensure(cpu), config.translation.source_lang, topics=topics
            )
        return FasterWhisperProvider(
            cpu_model=lambda: self._ensure(cpu),
            gpu_model=gpu_path,
            source_lang=config.translation.source_lang,
            compute_type_gpu=config.asr.compute_type_gpu,
            compute_type_cpu=config.asr.compute_type_cpu,
            health_callback=self._health,
        )

    def _vad_config(self, cpu: str) -> VadConfig:
        """The settings that cut speech into phrases and decide how often a draft goes out."""
        vad = self._config.vad
        if cpu not in (PARAKEET, PARAKEET_EN):
            return vad
        # Its captions come sooner only if the drafts do too. Zero still means no drafts.
        cadence = min(vad.partial_cadence_ms, FAST_CADENCE_MS)
        return vad.model_copy(update={"partial_cadence_ms": cadence})

    # --- the whole pipeline ----------------------------------------------------------------

    def pipeline(self) -> Pipeline:
        """Load every model of the session and connect them. Nothing runs until `start()`."""
        from subglass.vad.chunker import VadChunker
        from subglass.vad.silero import OnnxSileroVad

        config = self._config
        # First the downloads, one after another: the panel has room for one percentage.
        engine = OnnxSileroVad(self._ensure(SILERO) / "silero_vad_v5.onnx")
        for model_id in translation_models(config):
            self._ensure(model_id)
        gpu, cpu = asr_model_ids(config, self._profile)
        gpu_path = self._gpu_model(gpu) if gpu else None
        if gpu_path is None:
            self._ensure(cpu)
        glossary = LocalJsonGlossaryRepository(glossary_paths(config), config.glossary.hot_reload)
        # Then the two big models side by side, which takes a third less time.
        speech = _in_background(lambda: self._recogniser(gpu_path, cpu, glossary))
        try:
            translator = self._translator(glossary)
        finally:
            wait([speech])  # after a failure nothing may load behind the next attempt
        return Pipeline(
            lambda emit, health: CaptureThread(
                emit, config.audio.device_id, config.audio.watchdog_silence_ms, health
            ),
            VadChunker(self._vad_config(cpu), engine),
            speech.result(),
            translator,
            AsrStabilizer(topic_hint(config)),
            MetricsRegistry(config.observability.metrics_window_size),
            self._health,
        )


def _in_background[T](task: Callable[[], T]) -> Future[T]:
    """Like an executor, but its thread does not keep SubGlass alive after the user quits."""
    future: Future[T] = Future()

    def work() -> None:
        try:
            future.set_result(task())
        except Exception as error:  # `result()` raises it again on the thread that asks
            future.set_exception(error)

    threading.Thread(target=work, name="SpeechModelLoader", daemon=True).start()
    return future

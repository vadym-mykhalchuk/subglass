"""Composition root: builds the pipeline in the background and drives the UI."""

from __future__ import annotations

import os
import queue
import signal
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import TracebackType

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import QApplication

from subglass.asr.faster_whisper import FasterWhisperProvider
from subglass.asr.stabilizer import AsrStabilizer
from subglass.audio.capture import CaptureThread
from subglass.config.loader import asset_path, data_dir, load_config, save_config
from subglass.config.models_store import (
    SILERO,
    ModelMissingError,
    ModelsStore,
    Profile,
    asr_model_ids,
    mt_model_id,
)
from subglass.config.schema import SubGlassConfig
from subglass.contracts.models import (
    HealthCallback,
    LockMode,
    OverlayRenderPayload,
    PipelineHealthEvent,
    StatusBadge,
    now_ms,
)
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.mt.base import IdentityTranslationProvider, TranslationProvider
from subglass.mt.circuit_breaker import CircuitBreakerTranslationProvider
from subglass.mt.cloud_api import DeepLTranslator, OpenAICompatibleTranslator
from subglass.mt.ctranslate2_local import CTranslate2Translator
from subglass.mt.service import GlossaryTranslationService
from subglass.observability.logging import LOGGER, log_health, setup_logging
from subglass.observability.metrics import MetricsRegistry
from subglass.pipeline.orchestrator import Pipeline
from subglass.ui.overlay_state import SubtitleState
from subglass.ui.overlay_window import OverlayWindow
from subglass.ui.tray import SystemTrayController
from subglass.ui.win32_interop import (
    GlobalHotkeyManager,
    enable_per_monitor_dpi_v2,
    hide_from_capture,
    is_first_instance,
)

UI_TICK_MS = 33
MIN_CPU_CADENCE_MS = 1500
# Steers Whisper towards the right spelling of terms it rarely hears.
DOMAIN_HINT = "Software engineering talk: closure, deadlock, mutex, sharding, CI/CD, Node.js, C++."
_NOTIFY_CODES = {
    "HOTKEY_CONFLICT",
    "CONFIG_QUARANTINED",
    "VRAM_PRESSURE_DEGRADE",
    "LANGUAGE_FAILED",
    "SCREEN_SHARE_VISIBLE",
}


def resolve_profile(requested: str) -> Profile:
    if requested != "auto":
        return "gpu" if requested == "gpu" else "cpu"
    import ctranslate2

    return "gpu" if ctranslate2.get_cuda_device_count() > 0 else "cpu"


def partial_cadence(configured_ms: int, profile: Profile) -> int:
    """On a CPU rolling partials stay off unless the user picked a slow cadence on purpose."""
    return configured_ms if profile == "gpu" or configured_ms >= MIN_CPU_CADENCE_MS else 0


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
    """Loads models. Every method may block for seconds, so call it off the UI thread."""

    def __init__(
        self, config: SubGlassConfig, health: HealthCallback, notice: Callable[[str], None]
    ) -> None:
        self._config = config
        self._health = health
        self._notice = notice
        self._profile = resolve_profile(config.asr.profile)
        self._store = ModelsStore(offline=config.runtime.offline_mode)
        self._local: dict[str, CTranslate2Translator] = {}

    def _ensure(self, model_id: str) -> Path:
        return self._store.ensure(
            model_id,
            lambda name, done, total: self._notice(f"Downloading {name}: {done * 100 // total}%"),
        )

    def provider(self, target_lang: str) -> TranslationProvider:
        translation = self._config.translation
        model_id = mt_model_id(translation.source_lang, target_lang)
        if translation.mt_provider == "identity" or model_id is None:
            return IdentityTranslationProvider()
        if model_id not in self._local:
            threads = 4 if self._profile == "gpu" else 2
            self._local[model_id] = CTranslate2Translator(self._ensure(model_id), threads)
        local = self._local[model_id]
        if translation.mt_provider == "ctranslate2":
            return local
        cloud = (
            DeepLTranslator
            if translation.mt_provider == "cloud_deepl"
            else OpenAICompatibleTranslator
        )
        return CircuitBreakerTranslationProvider(
            cloud(translation.cloud_timeout_ms), local, self._health
        )

    def pipeline(self) -> Pipeline:
        from subglass.vad.chunker import VadChunker
        from subglass.vad.silero import OnnxSileroVad

        config = self._config
        vad = config.vad.model_copy(
            update={
                "partial_cadence_ms": partial_cadence(config.vad.partial_cadence_ms, self._profile)
            }
        )
        engine = OnnxSileroVad(self._ensure(SILERO) / "silero_vad_v5.onnx")
        gpu, cpu = asr_model_ids(config, self._profile)
        target_lang = config.translation.target_lang
        translator = GlossaryTranslationService(
            LocalJsonGlossaryRepository(glossary_paths(config), config.glossary.hot_reload),
            self.provider(target_lang),
            target_lang,
            config.glossary.lock_mode,
            self._health,
        )
        asr = FasterWhisperProvider(
            cpu_model=lambda: self._ensure(cpu),
            gpu_model=self._ensure(gpu) if gpu else None,
            source_lang=config.translation.source_lang,
            compute_type_gpu=config.asr.compute_type_gpu,
            compute_type_cpu=config.asr.compute_type_cpu,
            health_callback=self._health,
        )
        return Pipeline(
            lambda emit, health: CaptureThread(
                emit, config.audio.device_id, config.audio.watchdog_silence_ms, health
            ),
            VadChunker(vad, engine),
            asr,
            translator,
            AsrStabilizer(DOMAIN_HINT if config.translation.source_lang == "en" else ""),
            MetricsRegistry(config.observability.metrics_window_size),
            self._health,
        )


class SubGlassApp:
    """Owns the UI. Worker threads talk to it only through queues it polls."""

    def __init__(self, config: SubGlassConfig, early_events: list[PipelineHealthEvent]) -> None:
        self._config = config
        self._events: queue.SimpleQueue[PipelineHealthEvent] = queue.SimpleQueue()
        self._pipeline: Pipeline | None = None
        self._factory: PipelineFactory | None = None
        self._failed = False
        self._closing = threading.Event()
        self._notice = "Starting…"
        self._latency_ms = 0.0
        self._status: StatusBadge = "reconnecting"
        self._state = SubtitleState(config.ui.max_visible_utterances, config.ui.subtitle_ttl_ms)
        self.window = OverlayWindow(config.ui, config.overlay)
        self.tray = SystemTrayController(
            QIcon(str(asset_path("assets/icons/subglass_tray.ico"))),
            config,
            languages=("uk", "pl", "ru", "en"),
            on_interactive=self.toggle_interactive,
            on_pause=self.toggle_pause,
            on_hide=self.toggle_hidden,
            on_bilingual=self.set_bilingual,
            on_hide_from_share=self.set_hidden_from_share,
            on_language=self.set_language,
            on_open_folder=lambda: os.startfile(data_dir()),
            on_quit=self.quit,
        )
        self.window.tray_menu = self.tray.menu
        self.tray.interactive.setChecked(config.ui.interaction_mode == "interactive")
        self._hotkeys = GlobalHotkeyManager(self.report)
        app = QApplication.instance()
        assert app is not None
        app.installNativeEventFilter(self._hotkeys)
        self._hotkeys.register(config.ui.hotkey_toggle_interactive, self.toggle_interactive)
        self._hotkeys.register(config.ui.hotkey_pause, self.toggle_pause)
        self._hotkeys.register(config.ui.hotkey_hide, self.toggle_hidden)
        for event in early_events:
            self.report(event)
        if config.ui.hide_from_screen_share:
            self._hide_from_share(True)
        self._timer = QTimer()
        self._timer.timeout.connect(self._tick)
        self._timer.start(UI_TICK_MS)
        self._builder = threading.Thread(target=self._build, name="ModelLoader", daemon=True)

    def start(self) -> None:
        self.window.show()
        self._builder.start()

    def report(self, event: PipelineHealthEvent) -> None:
        """Safe to call from any thread."""
        log_health(event)
        self._events.put(event)

    def _set_notice(self, text: str) -> None:
        self._notice = text

    def _build(self) -> None:
        try:
            self._factory = PipelineFactory(self._config, self.report, self._set_notice)
            self._set_notice("Loading models…")
            pipeline = self._factory.pipeline()
            if self._closing.is_set():
                return
            pipeline.start()
            self._pipeline = pipeline
            self._set_notice("")
            chosen = self._config.translation.target_lang
            if chosen != pipeline.translator.target_lang:  # picked in the tray while loading
                self._switch_language(chosen)
        except Exception as error:
            self._fail(error)

    def _fail(self, error: Exception) -> None:
        LOGGER.exception("startup failed", extra={"component": "overlay"})
        self._failed = True
        self._set_notice(
            "Not enough free memory for the models. Close some programs and start SubGlass again."
            if isinstance(error, MemoryError)
            else str(error)
        )
        if isinstance(error, ModelMissingError):
            self.report(PipelineHealthEvent("asr", "error", "MODEL_MISSING_OFFLINE", str(error)))

    def _tick(self) -> None:
        pipeline = self._pipeline
        while pipeline is not None:
            try:
                segment = pipeline.render_queue.get(0)
            except queue.Empty:
                break
            if segment is not None and self._state.apply(segment, now_ms()) and segment.is_final:
                self._latency_ms = segment.end_to_end_latency_ms
        while not self._events.empty():
            event = self._events.get()
            if event.code in _NOTIFY_CODES:
                self.tray.notify(event.message)
            if event.code in ("LANGUAGE_CHANGED", "LANGUAGE_FAILED"):
                self._settle_language()
        status = self._current_status()
        if status != self._status:
            self._status = status
            self.tray.set_status(status)
        payload = OverlayRenderPayload(
            self._state.visible(now_ms()), status, self.window.interaction_mode, self._latency_ms
        )
        self.window.show_payload(payload, self._notice)

    def _current_status(self) -> StatusBadge:
        if self._failed:
            return "error"
        return self._pipeline.status if self._pipeline else "reconnecting"

    def toggle_interactive(self) -> None:
        interactive = self.window.interaction_mode != "interactive"
        self.window.set_interaction_mode("interactive" if interactive else "click_through")
        self.tray.interactive.setChecked(interactive)

    def toggle_pause(self) -> None:
        pipeline = self._pipeline
        if pipeline is not None:
            pipeline.resume() if pipeline.status == "paused" else pipeline.pause()
        self.tray.paused.setChecked(pipeline is not None and pipeline.status == "paused")

    def toggle_hidden(self) -> None:
        self.window.setVisible(not self.window.isVisible())
        self.tray.hidden.setChecked(not self.window.isVisible())

    def set_bilingual(self, enabled: bool) -> None:
        mode: LockMode = "bilingual_gloss" if enabled else "exact"
        self._config.glossary.lock_mode = mode
        if self._pipeline is not None:
            self._pipeline.translator.lock_mode = mode

        def edit(saved: SubGlassConfig) -> None:
            saved.glossary.lock_mode = mode

        _edit_saved_config(edit)

    def set_hidden_from_share(self, hidden: bool) -> None:
        if not self._hide_from_share(hidden):
            return

        def edit(saved: SubGlassConfig) -> None:
            saved.ui.hide_from_screen_share = hidden

        _edit_saved_config(edit)

    def _hide_from_share(self, hidden: bool) -> bool:
        """Never leave the box ticked when the subtitles are in fact visible to others."""
        done = hide_from_capture(int(self.window.winId()), hidden)
        if not done:
            self.tray.hide_from_share.setChecked(not hidden)
            text = "Windows refused to change this. Others see the subtitles when you share."
            self.report(PipelineHealthEvent("overlay", "warning", "SCREEN_SHARE_VISIBLE", text))
        return done

    def set_language(self, language: str) -> None:
        self._config.translation.target_lang = language
        if self._pipeline is not None:
            threading.Thread(target=self._switch_language, args=(language,), daemon=True).start()

    def _settle_language(self) -> None:
        """Show and save the language in use. Only the UI thread writes the config file."""
        language = self._config.translation.target_lang
        current = self.tray.languages.get(language)
        if current is not None:
            current.setChecked(True)

        def edit(saved: SubGlassConfig) -> None:
            saved.translation.target_lang = language

        _edit_saved_config(edit)

    def _switch_language(self, language: str) -> None:
        assert self._factory is not None and self._pipeline is not None
        try:
            provider = self._factory.provider(language)
        except Exception as error:  # keep translating to the previous language
            self._config.translation.target_lang = self._pipeline.translator.target_lang
            LOGGER.exception("language switch failed", extra={"component": "translator"})
            self.report(PipelineHealthEvent("translator", "error", "LANGUAGE_FAILED", str(error)))
            return
        finally:
            self._set_notice("")
        if self._config.translation.target_lang == language:  # the user may have switched again
            translator = self._pipeline.translator
            translator.provider, translator.target_lang = provider, language
            self.report(PipelineHealthEvent("translator", "info", "LANGUAGE_CHANGED", language))

    def quit(self) -> None:
        application = QApplication.instance()
        assert application is not None
        application.quit()

    def shutdown(self) -> None:
        self._closing.set()
        self._timer.stop()
        if self._pipeline is not None:
            self._pipeline.stop()
        self._hotkeys.unregister_all()
        application = QApplication.instance()
        assert application is not None
        application.removeNativeEventFilter(self._hotkeys)
        self.tray.icon.hide()
        placement = self.window.placement()

        def edit(saved: SubGlassConfig) -> None:
            saved.overlay = placement

        _edit_saved_config(edit)


def _edit_saved_config(edit: Callable[[SubGlassConfig], None]) -> None:
    """Change the file, not the session config, which may hold command line overrides."""
    saved = load_config()
    edit(saved)
    save_config(saved)


def log_unhandled(
    kind: type[BaseException], error: BaseException, trace: TracebackType | None
) -> None:
    """Without a custom hook PyQt aborts the whole process when a slot raises."""
    LOGGER.error("unhandled error", exc_info=(kind, error, trace), extra={"component": "overlay"})


def run(
    profile: str | None = None,
    source_lang: str | None = None,
    target_lang: str | None = None,
    offline: bool = False,
) -> int:
    if not is_first_instance():  # a second copy would run without its hotkeys
        print("SubGlass is already running.")
        return 0
    enable_per_monitor_dpi_v2()
    application = QApplication(sys.argv[:1])
    application.setApplicationName("SubGlass")
    application.setQuitOnLastWindowClosed(False)

    early_events: list[PipelineHealthEvent] = []
    config = load_config(early_events.append)
    if profile:
        config.asr.profile = profile  # type: ignore[assignment]  # argparse limits the choices
    if source_lang:
        config.translation.source_lang = source_lang
    if target_lang:
        config.translation.target_lang = target_lang
    if offline:
        config.runtime.offline_mode = True
    setup_logging(config)
    sys.excepthook = log_unhandled

    app = SubGlassApp(config, early_events)
    # Python handles Ctrl+C only between bytecodes; the UI timer gives it that chance.
    signal.signal(signal.SIGINT, lambda *_: app.quit())
    app.start()
    code = application.exec()
    app.shutdown()
    return code

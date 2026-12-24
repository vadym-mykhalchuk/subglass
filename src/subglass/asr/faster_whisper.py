"""faster-whisper backend: CUDA int8_float16 with a one-way fallback to CPU int8."""

from __future__ import annotations

import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import psutil

from subglass.config.schema import SPOKEN
from subglass.contracts.models import (
    SAMPLE_RATE_HZ,
    HealthCallback,
    Pcm,
    PipelineHealthEvent,
    SpeechSegment,
    TranscriptSegment,
    WordTiming,
    ignore_health,
)

ModelLoader = Callable[..., Any]
# Beam search costs a CPU more latency than it buys accuracy on short utterances.
_FINAL_BEAM = {"cuda": 5, "cpu": 1}
# Wrong guesses about the language stayed below this, right ones soon rise above it.
_SURE = 0.8


def without_padding(features: Any) -> Any:
    """Drop the zeros that pad every phrase to 30 s, except 4 s of them.

    With 2 s, or a window under 10 s, Whisper misheard more words of a strong accent.
    """
    used = int(np.flatnonzero(features.any(axis=0)).max(initial=-1)) + 1
    return features[:, : max(used + 400, 1000)]  # 100 frames are one second


def _load_whisper_model(path: str, **options: Any) -> Any:
    """The real loader. Tests pass their own, so they need no weights."""
    from faster_whisper import WhisperModel

    class ListeningModel(WhisperModel):  # type: ignore[misc]
        """Whisper that skips the padding and tells which language it hears."""

        # A GPU is fast enough with the full window, and nobody has checked it with a short one.
        on_gpu = options["device"] != "cpu"
        full_window = False
        detect = False
        heard: dict[str, float] = {}  # noqa: RUF012  # replaced, never changed

        def encode(self, features: Any) -> Any:
            full = self.on_gpu or self.full_window
            output = super().encode(features if full else without_padding(features))
            if self.detect:  # on the output that is needed anyway, so it costs about 20 ms
                found = self.model.detect_language(output)[0]
                self.heard = {token[2:-2]: probability for token, probability in found}
            return output

    return ListeningModel(path, **options)


def _collapsed(parts: list[Any]) -> bool:
    """Whisper gave up on speech it could hear: a stray word or a loop instead of a sentence."""
    if not parts:
        return False
    looped = max(p.compression_ratio for p in parts) > 2.4
    return looped or float(np.mean([p.avg_logprob for p in parts])) < -1.0


class FasterWhisperProvider:
    """Loads `gpu_model` when given, otherwise (or after a GPU failure) `cpu_model`."""

    def __init__(
        self,
        cpu_model: Callable[[], Path],
        gpu_model: Path | None = None,
        source_lang: str = "en",
        compute_type_gpu: str = "int8_float16",
        compute_type_cpu: str = "int8",
        health_callback: HealthCallback = ignore_health,
        load_model: ModelLoader = _load_whisper_model,
    ) -> None:
        self._cpu_model = cpu_model  # lazy: a GPU user needs these weights only after an OOM
        self._detect = source_lang == "auto"
        self._source_lang = "en" if self._detect else source_lang
        self._compute_cpu = compute_type_cpu
        self._health = health_callback
        self._load = load_model
        self.degraded = False
        self._model: Any = None
        if gpu_model is None:
            self._load_cpu()
            return
        try:
            self._device = "cuda"
            self._model = self._load(str(gpu_model), device="cuda", compute_type=compute_type_gpu)
            self._model_id = gpu_model.name
        except RuntimeError as error:  # out of memory, missing CUDA libraries, old driver
            self._degrade(error)

    @property
    def model_id(self) -> str:
        return self._model_id

    @property
    def device(self) -> str:
        return self._device

    def _load_cpu(self) -> None:
        """Use half of the real cores, at most four. The others are for translation and the user."""
        path = self._cpu_model()
        threads = min(4, max(1, (psutil.cpu_count(logical=False) or 2) // 2))
        self._device = "cpu"
        self._model = self._load(
            str(path), device="cpu", compute_type=self._compute_cpu, cpu_threads=threads
        )
        self._model_id = path.name

    def _degrade(self, error: RuntimeError) -> None:
        """Go on without the graphics card. Only a new pipeline tries it again."""
        self._model = None  # free the VRAM before loading anything else
        self._load_cpu()
        self.degraded = True
        self._health(
            PipelineHealthEvent(
                "asr", "warning", "VRAM_PRESSURE_DEGRADE", f"GPU failed, using the CPU: {error}"
            )
        )

    def _or_on_cpu[T](self, work: Callable[[], T]) -> T:
        """Do `work`, and once more on the CPU if the graphics card fails."""
        try:
            return work()
        except RuntimeError as error:
            if self._device == "cpu":
                raise
            self._degrade(error)
            return work()

    def warmup(self) -> None:
        """Decode a second of silence. Missing CUDA libraries show up only here, not on loading."""
        silence = np.zeros(SAMPLE_RATE_HZ, dtype=np.float32)
        self._or_on_cpu(lambda: self._decode(silence, "", beam=1))

    def _decode(
        self, audio: Pcm, prompt: str, *, partial: bool = False, beam: int | None = None
    ) -> list[Any]:
        """One run of Whisper. A draft (`partial`) gets the quickest settings."""
        self._model.detect = self._detect
        segments, _info = self._model.transcribe(
            audio,
            language=self._source_lang,
            beam_size=beam or (1 if partial else _FINAL_BEAM[self._device]),
            temperature=0.0,
            initial_prompt=prompt or None,
            condition_on_previous_text=False,
            # Only finals use word alignment to de-duplicate hard cuts.
            # Keep the GPU path unchanged, including its warmup.
            word_timestamps=self._device != "cpu" or not partial,
            vad_filter=False,
        )
        return list(segments)  # the generator does the work, so errors surface here

    def _language_changed(self, draft: bool) -> bool:
        """With automatic detection: is this phrase surely in another language? Then remember it."""
        if not self._detect:
            return False
        # `encode()` has just filled this in.
        heard = self._model.heard
        best = max(SPOKEN, key=lambda language: heard.get(language, 0.0))
        # The first seconds of a Ukrainian phrase often pass for Russian.
        too_early = draft and {best, self._source_lang} == {"ru", "uk"}
        if best == self._source_lang or heard.get(best, 0.0) < _SURE or too_early:
            return False
        self._source_lang = best
        return True

    def _second_try(self, audio: Pcm, parts: list[Any]) -> list[Any]:
        """The prompt and the short window can derail Whisper, so listen again without them."""
        self._model.full_window = True
        try:
            retry = self._decode(audio, "")
        finally:
            self._model.full_window = False
        return parts if _collapsed(retry) else retry

    def transcribe(self, segment: SpeechSegment, initial_prompt: str = "") -> TranscriptSegment:
        """Recognise one phrase, a second time if the first result makes no sense."""
        started = time.perf_counter()
        audio, partial = segment.audio_f32, segment.is_partial
        parts = self._or_on_cpu(lambda: self._decode(audio, initial_prompt, partial=partial))
        if self._language_changed(partial):  # the prompt was in the old language
            parts = self._decode(audio, "", partial=partial)
        if not partial and _collapsed(parts):
            parts = self._second_try(audio, parts)
        return TranscriptSegment(
            segment_id=segment.segment_id,
            utterance_id=segment.utterance_id,
            revision=segment.revision,
            segment_end_ms=segment.end_ms,
            is_final=not partial,
            source_lang=self._source_lang,
            text="".join(part.text for part in parts).strip(),
            words=_word_timings(parts, segment.start_ms),
            asr_latency_ms=(time.perf_counter() - started) * 1000,
            avg_logprob=float(np.mean([p.avg_logprob for p in parts])) if parts else 0.0,
            no_speech_prob=float(np.mean([p.no_speech_prob for p in parts])) if parts else 1.0,
            compression_ratio=max((float(p.compression_ratio) for p in parts), default=0.0),
        )


def _word_timings(parts: list[Any], start_ms: int) -> list[WordTiming]:
    """Whisper counts seconds from the start of the phrase, SubGlass milliseconds of the clock."""
    return [
        WordTiming(
            word.word,
            start_ms + round(word.start * 1000),
            start_ms + round(word.end * 1000),
            word.probability,
        )
        for part in parts
        for word in part.words or []
    ]

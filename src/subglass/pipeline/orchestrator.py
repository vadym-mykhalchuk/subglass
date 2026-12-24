"""Wires capture -> VAD -> ASR -> translation and owns the worker threads.

The way of a phrase from the speakers to the screen:

1. `CaptureThread` records what Windows plays and cuts it into frames of 32 ms.
2. `_vad_loop` asks the VAD whether a frame is speech and joins such frames into a phrase. While
   the phrase goes on, it already sends drafts of it, about two a second.
3. `_asr_loop` turns the phrase into text and drops what Whisper has only imagined.
4. `_mt_loop` finds the IT terms, translates the rest and puts the terms back.
5. The UI takes the subtitle out of `render_queue` and draws it.

Every step has a thread of its own, and a queue leads to the next one. So a slow step never holds up
the recording. Its queue drops drafts and old sound instead, by the rules in `queues.py`.

`None` in a queue means that nothing more will come. Each thread passes it on and ends.
"""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from typing import Protocol

from subglass.asr.base import ASRProvider
from subglass.asr.stabilizer import AsrStabilizer
from subglass.contracts.models import (
    AudioFrame,
    HealthCallback,
    PipelineHealthEvent,
    SpeechSegment,
    StatusBadge,
    TranscriptSegment,
    TranslationSegment,
    ignore_health,
    now_ms,
)
from subglass.mt.circuit_breaker import CircuitBreakerTranslationProvider
from subglass.mt.service import GlossaryTranslationService
from subglass.observability.logging import LOGGER
from subglass.observability.metrics import MetricsRegistry
from subglass.pipeline.queues import (
    AudioFrameQueue,
    RenderQueue,
    TranscriptQueue,
    VadSegmentQueue,
)
from subglass.vad.chunker import VadChunker

DRAIN_BUDGET_S = 1.5
_STOP_BUDGET_S = 2.0
_POLL_S = 0.1


class Capture(Protocol):
    """What the pipeline needs from `CaptureThread`. Tests and benchmarks have their own."""

    paused: threading.Event

    @property
    def state(self) -> str: ...

    def start(self) -> None: ...
    def stop(self) -> None: ...
    def join(self, timeout: float | None = None) -> None: ...
    def is_alive(self) -> bool: ...


class Pipeline:
    """One set of loaded models and the threads that use them.

    Another recogniser means another `Pipeline`. The language of the subtitles can change meanwhile.
    """

    def __init__(
        self,
        make_capture: Callable[[Callable[[AudioFrame], None], HealthCallback], Capture],
        chunker: VadChunker,
        asr: ASRProvider,
        translator: GlossaryTranslationService,
        stabilizer: AsrStabilizer | None = None,
        metrics: MetricsRegistry | None = None,
        health_callback: HealthCallback = ignore_health,
    ) -> None:
        self._downstream_health = health_callback
        self._chunker = chunker
        self._asr = asr
        self.translator = translator
        self._stabilizer = stabilizer or AsrStabilizer()
        self.metrics = metrics or MetricsRegistry()
        self.audio_queue = AudioFrameQueue(self.report)
        self.vad_queue = VadSegmentQueue(self.report)
        self.transcript_queue = TranscriptQueue(self.report)
        self.render_queue = RenderQueue(self.report)
        self._capture = make_capture(self.audio_queue.put, self.report)
        self._drain_deadline = float("inf")
        self._flush = threading.Event()
        self._next_hint: str | None = None
        self._busy_ms = 0.0
        self._workers = [
            threading.Thread(target=self._vad_loop, name="VadChunkerThread", daemon=True),
            threading.Thread(target=self._asr_loop, name="AsrWorkerThread", daemon=True),
            threading.Thread(target=self._mt_loop, name="TranslationGlossaryThread", daemon=True),
        ]

    def report(self, event: PipelineHealthEvent) -> None:
        """Count an event, then pass it on to the app."""
        self.metrics.count(event.code)
        self._downstream_health(event)

    @property
    def threads(self) -> list[Capture | threading.Thread]:
        return [self._capture, *self._workers]

    @property
    def status(self) -> StatusBadge:
        """The worst thing that is true now."""
        if self._capture.state == "error" or not all(w.is_alive() for w in self._workers):
            return "error"
        if self._capture.paused.is_set():
            return "paused"
        if self._capture.state == "reconnecting":
            return "reconnecting"
        cloud_down = any(
            isinstance(provider, CircuitBreakerTranslationProvider) and provider.is_open
            for provider in self.translator.providers
        )
        return "degraded" if cloud_down or self._degraded_asr() else "listening"

    def _degraded_asr(self) -> bool:
        """The graphics card has failed. After `stop()` there is no recogniser to ask."""
        return bool(getattr(getattr(self, "_asr", None), "degraded", False))

    def start(self) -> None:
        """Try the recogniser once, then start the threads, the last of the chain first."""
        self._asr.warmup()
        for worker in reversed(self._workers):
            worker.start()
        self._capture.start()

    def set_topic(self, hint: str) -> None:
        """Works from the next phrase on. The recogniser thread takes it, so no lock is needed."""
        self._next_hint = hint

    def pause(self) -> None:
        self._capture.paused.set()
        self._flush.set()  # finish the sentence that was being spoken

    def resume(self) -> None:
        self._capture.paused.clear()

    def stop(self) -> bool:
        """Drain for 1.5 s, return within 2 s and report whether every thread ended.

        shortcut: a segment already inside Whisper cannot be interrupted, so its daemon thread may
        outlive this call by a second or two; that matters only if SubGlass is ever embedded.
        """
        if not self._workers[0].is_alive():
            return True
        started = time.monotonic()
        # From here on the threads skip whatever still waits after the deadline.
        self._drain_deadline = started + DRAIN_BUDGET_S
        self._capture.stop()
        self._capture.join(DRAIN_BUDGET_S)
        # The end mark follows the last frame through all queues and stops one thread after another.
        self.audio_queue.put(None)
        for worker in self._workers:
            worker.join(max(0.0, started + _STOP_BUDGET_S - time.monotonic()))
        clean = not any(thread.is_alive() for thread in self.threads)
        LOGGER.info(
            "stopped", extra={"component": "overlay", "metrics": {"clean": clean, **self._stats()}}
        )
        return clean

    def _stats(self) -> dict[str, float]:
        """Typical and slow times of every stage and the counted events, for the log."""
        snapshot = self.metrics.snapshot()
        latency = {
            f"{stage}_{name}_ms": round(values[name], 1)
            for stage, values in snapshot.items()
            for name in ("p50", "p95")
        }
        return latency | {code: float(n) for code, n in self.metrics.counters().items()}

    def _expired(self) -> bool:
        """`stop()` has no time left, so what still waits is skipped."""
        return time.monotonic() > self._drain_deadline

    def _vad_loop(self) -> None:
        """Frames in, phrases and drafts out."""
        while True:
            # After a pause: every frame has been heard, so finish the phrase that was cut off.
            if self._flush.is_set() and not self.audio_queue.qsize():
                self._flush.clear()
                self._forward(self._chunker.flush())
            try:
                frame = self.audio_queue.get(_POLL_S)
            except queue.Empty:
                continue
            if frame is None:
                break
            started = time.perf_counter()
            try:
                # Fewer drafts while the recogniser cannot keep up.
                self._chunker.adjust_cadence(self._busy_ms)
                self._forward(self._chunker.push(frame))
            except Exception:
                LOGGER.exception("speech detection failed", extra={"component": "vad"})
            self.metrics.record("vad", (time.perf_counter() - started) * 1000)
        self._forward(self._chunker.flush())
        self.vad_queue.put(None)

    def _forward(self, segments: list[SpeechSegment]) -> None:
        for segment in segments:
            self.vad_queue.put(segment)

    def _asr_loop(self) -> None:
        """Phrases in, text out."""
        while (segment := self.vad_queue.get()) is not None:
            if self._expired():
                continue
            try:
                transcript = self._recognise(segment)
            except Exception:
                LOGGER.exception("speech recognition failed", extra={"component": "asr"})
                continue
            if transcript is not None:
                self.transcript_queue.put(transcript)
        self.transcript_queue.put(None)
        # The parts of a pipeline refer to each other, so without this a stopped one would keep
        # its model in memory while the next pipeline loads another.
        del self._asr

    def _recognise(self, segment: SpeechSegment) -> TranscriptSegment | None:
        """The cleaned text of a phrase, or None when it holds nothing worth showing."""
        if self._next_hint is not None:  # the user has picked another topic
            self._stabilizer.set_hint(self._next_hint)
            self._next_hint = None
        raw = self._asr.transcribe(segment, self._stabilizer.initial_prompt)
        # How busy the recogniser is decides how often the VAD thread sends drafts. The value
        # rises at once and falls slowly, so one quick phrase does not start a flood.
        if segment.is_partial:
            self._busy_ms = max(raw.asr_latency_ms, self._busy_ms * 0.7)
        else:
            self._busy_ms *= 0.5
        self.metrics.record("asr", raw.asr_latency_ms)
        return self._stabilizer.process(segment, raw)

    def _mt_loop(self) -> None:
        """Text in, subtitles out."""
        while (transcript := self.transcript_queue.get()) is not None:
            if self._expired():
                continue
            try:
                translated = self.translator.translate(transcript)
            except Exception:
                LOGGER.exception("translation failed", extra={"component": "translator"})
                translated = _untranslated(transcript)
            self.metrics.record("glossary_mt", translated.mt_latency_ms)
            if translated.is_final:
                self.metrics.record("end_to_end", translated.end_to_end_latency_ms)
                _log_subtitle(transcript, translated)
            self.render_queue.put(translated)


def _untranslated(transcript: TranscriptSegment) -> TranslationSegment:
    """The original sentence is still more useful than an empty overlay."""
    return TranslationSegment(
        segment_id=transcript.segment_id,
        utterance_id=transcript.utterance_id,
        revision=transcript.revision,
        segment_end_ms=transcript.segment_end_ms,
        is_final=transcript.is_final,
        source_lang=transcript.source_lang,
        target_lang=transcript.source_lang,
        source_text=transcript.text,
        translated_text=transcript.text,
        locked_terms=[],
        mt_latency_ms=0.0,
        end_to_end_latency_ms=float(now_ms() - transcript.segment_end_ms),
        provider_id="none:translation_failed",
    )


def _log_subtitle(transcript: TranscriptSegment, translated: TranslationSegment) -> None:
    """The log keeps the two texts only when the user has allowed it in `config.toml`."""
    LOGGER.info(
        "subtitle",
        extra={
            "component": "translator",
            "utterance_id": translated.utterance_id,
            "source_text": translated.source_text,
            "translated_text": translated.translated_text,
            "metrics": {
                "asr_ms": round(transcript.asr_latency_ms, 1),
                "mt_ms": round(translated.mt_latency_ms, 1),
                "end_to_end_ms": translated.end_to_end_latency_ms,
                "provider": translated.provider_id,
            },
        },
    )

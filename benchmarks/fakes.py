"""Deterministic stand-ins for the models, shared by the benchmarks and the e2e tests."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable

import numpy as np

from subglass.contracts.models import (
    AudioFrame,
    HealthCallback,
    Pcm,
    SentinelStyle,
    SpeechSegment,
    TranscriptSegment,
)

PHRASES = {
    "A closure captures variables from its lexical scope.": (
        "GLOSS00 захоплює змінні зі своєї лексичної області видимості."
    ),
    "Two threads entered a deadlock waiting on mutexes.": (
        "Два потоки потрапили у GLOSS00, очікуючи на GLOSS01."
    ),
    "Horizontal sharding distributes database writes across nodes.": (
        "Горизонтальний GLOSS00 розподіляє записи бази даних між вузлами."
    ),
}


class EnergyVad:
    """Loud means speech."""

    def score(self, pcm_f32: Pcm) -> float:
        return 0.95 if float(np.abs(pcm_f32).mean()) > 0.03 else 0.02

    def reset_state(self) -> None: ...


class ScriptedAsr:
    """Says the sentences one after another, one per utterance."""

    model_id = "mock"

    def __init__(self, sentences: Iterable[str] = PHRASES) -> None:
        self._sentences = list(sentences)
        self._utterances: list[str] = []
        self._count = 0

    def warmup(self) -> None: ...

    def transcribe(self, segment: SpeechSegment, initial_prompt: str = "") -> TranscriptSegment:
        if segment.utterance_id not in self._utterances:
            self._utterances = [*self._utterances[-3:], segment.utterance_id]
            self._count += 1
        text = self._sentences[(self._count - 1) % len(self._sentences)]
        return TranscriptSegment(
            segment_id=segment.segment_id,
            utterance_id=segment.utterance_id,
            revision=segment.revision,
            segment_end_ms=segment.end_ms,
            is_final=not segment.is_partial,
            source_lang="en",
            text=text,
            words=[],
            asr_latency_ms=0.1,
            avg_logprob=-0.2,
            no_speech_prob=0.01,
            compression_ratio=1.2,
        )


class PhraseBook:
    """Knows the translation of every sentence in PHRASES, whatever was protected in it."""

    provider_id = "mock"
    sentinel_style: SentinelStyle = "nmt_token"

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        for source, translated in PHRASES.items():
            if source.split()[-1] == text.split()[-1] or source.split()[0] == text.split()[0]:
                return translated
        raise KeyError(text)


class ManualCapture(threading.Thread):
    """A capture stage whose frames come from whoever calls `emit`."""

    def __init__(self, emit: Callable[[AudioFrame], None], health: HealthCallback) -> None:
        super().__init__(daemon=True)
        self.state = "listening"
        self.paused = threading.Event()
        self.emit = emit
        self.health = health
        self._stopping = threading.Event()

    def run(self) -> None:
        self._stopping.wait()

    def stop(self) -> None:
        self._stopping.set()


def tone(seconds: float, level: float = 0.3, rate: int = 48_000, channels: int = 2) -> Pcm:
    """Interleaved sound with a speech-like 4 Hz envelope that never falls silent."""
    t = np.arange(round(seconds * rate)) / rate
    envelope = 0.75 + 0.25 * np.sin(2 * np.pi * 4 * t)
    mono = level * envelope * np.sin(2 * np.pi * 220 * t)
    return np.repeat(mono.astype(np.float32), channels)


def noise(seconds: float, level: float = 0.005, rate: int = 48_000, channels: int = 2) -> Pcm:
    samples = np.random.default_rng(0).normal(0, level, round(seconds * rate) * channels)
    return samples.astype(np.float32)

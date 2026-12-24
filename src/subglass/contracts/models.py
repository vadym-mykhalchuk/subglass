"""Canonical payloads passed between pipeline threads."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from numpy.typing import NDArray

SAMPLE_RATE_HZ = 16_000
FRAME_SAMPLES = 512
FRAME_MS = 32

Pcm = NDArray[np.float32]
BoundaryReason = Literal[
    "vad_silence",
    "max_duration_soft_split",
    "max_duration_hard_cap",
    "interim_cadence",
    "flush_on_stop",
]
LockMode = Literal["exact", "preserve_plural_case", "bilingual_gloss"]
SentinelStyle = Literal["nmt_token", "xml_keep"]
StatusBadge = Literal["listening", "paused", "degraded", "reconnecting", "error"]
InteractionMode = Literal["click_through", "interactive"]
Component = Literal["capture", "vad", "asr", "translator", "glossary", "overlay", "config"]
Severity = Literal["info", "warning", "error", "critical"]


def now_ms() -> int:
    """A clock that only moves forward, even when Windows corrects the time."""
    return time.monotonic_ns() // 1_000_000


@dataclass(slots=True, frozen=True, eq=False)
class AudioFrame:
    """32 ms of 16 kHz mono audio; `timestamp_ms` is the time of its first sample."""

    seq_id: int
    timestamp_ms: int
    pcm_f32: Pcm
    source_device_id: str
    sample_rate_hz: int = SAMPLE_RATE_HZ
    channels: int = 1


@dataclass(slots=True, frozen=True, eq=False)
class SpeechSegment:
    """The sound of a phrase or, when `is_partial`, of its beginning.

    All versions of a phrase share `utterance_id`, and each has a higher `revision` than the last.
    """

    segment_id: str
    utterance_id: str
    revision: int
    start_ms: int
    end_ms: int
    audio_f32: Pcm
    is_partial: bool
    boundary_reason: BoundaryReason
    preroll_ms: int = 320

    @property
    def duration_ms(self) -> int:
        return self.end_ms - self.start_ms


@dataclass(slots=True, frozen=True)
class WordTiming:
    """One word with the space before it, so that joining the words gives the text."""

    word: str
    start_ms: int
    end_ms: int
    probability: float


@dataclass(slots=True, frozen=True)
class TranscriptSegment:
    """What the recogniser heard, with the numbers that tell how sure it is."""

    segment_id: str
    utterance_id: str
    revision: int
    segment_end_ms: int
    is_final: bool
    source_lang: str
    text: str
    words: list[WordTiming]
    asr_latency_ms: float
    avg_logprob: float
    no_speech_prob: float
    compression_ratio: float


@dataclass(slots=True, frozen=True)
class GlossaryMatch:
    """One term found in a phrase, with everything that its card shows."""

    term_id: str
    canonical_term: str
    matched_surface: str
    category: str
    start_char: int
    end_char: int
    placeholder_token: str
    lock_mode: LockMode
    definition_short: str
    uk_gloss: str = ""
    definition_ru: str = ""
    ru_gloss: str = ""
    definition_en: str = ""


@dataclass(slots=True, frozen=True)
class TranslationSegment:
    """A finished subtitle on its way to the screen."""

    segment_id: str
    utterance_id: str
    revision: int
    segment_end_ms: int
    is_final: bool
    source_lang: str
    target_lang: str
    source_text: str
    translated_text: str
    locked_terms: list[GlossaryMatch]
    mt_latency_ms: float
    end_to_end_latency_ms: float
    provider_id: str
    uncertain: bool = False  # the recogniser itself doubts what it heard


@dataclass(slots=True, frozen=True)
class RenderedUtterance:
    """A subtitle that is on the screen until `expires_ms`."""

    utterance_id: str
    revision: int
    source_text: str
    translated_text: str
    locked_terms: list[GlossaryMatch]
    is_final: bool
    created_ms: int
    expires_ms: int
    uncertain: bool = False


@dataclass(slots=True, frozen=True)
class OverlayRenderPayload:
    """Everything that one picture of the subtitle window depends on."""

    utterances: list[RenderedUtterance]
    status_badge: StatusBadge
    interaction_mode: InteractionMode
    latency_ms: float


@dataclass(slots=True, frozen=True)
class PipelineHealthEvent:
    """Operational event. `message` never carries transcript text."""

    component: Component
    severity: Severity
    code: str
    message: str
    metrics: dict[str, float | int | str] = field(default_factory=dict)
    timestamp_ms: int = field(default_factory=now_ms)


HealthCallback = Callable[[PipelineHealthEvent], None]


def ignore_health(_event: PipelineHealthEvent) -> None:
    """Default health callback."""

"""Removes hard-cut word duplicates and Whisper hallucinations."""

from __future__ import annotations

import re
from dataclasses import replace

from subglass.contracts.models import BoundaryReason, SpeechSegment, TranscriptSegment, WordTiming

_OVERLAP_WINDOW_MS = 256  # 192 ms of shared audio + 64 ms of timestamp jitter
_MAX_OVERLAP_WORDS = 3
_PROMPT_CHARS = 200
_MAX_STRIKES = 2


def _normalise(word: WordTiming) -> str:
    return re.sub(r"[^\w+#]", "", word.word).lower()


class AsrStabilizer:
    def __init__(self, domain_hint: str = "") -> None:
        self._hint = domain_hint
        self._history = ""
        self._prompt_enabled = True
        self._strikes = 0
        self._previous_reason: BoundaryReason | None = None
        self._previous_tail: list[str] = []

    @property
    def initial_prompt(self) -> str:
        if not self._prompt_enabled:
            return ""
        return f"{self._hint} {self._history}".strip()

    def process(
        self, segment: SpeechSegment, transcript: TranscriptSegment
    ) -> TranscriptSegment | None:
        """The cleaned transcript, or None when there is nothing worth showing."""
        hallucinated = bool(transcript.text) and (
            transcript.no_speech_prob > 0.65
            or transcript.avg_logprob < -1.0
            or transcript.compression_ratio > 2.4
        )
        if not transcript.is_final:
            return transcript if transcript.text and not hallucinated else None

        follows_hard_cut = self._previous_reason == "max_duration_hard_cap"
        previous_tail = self._previous_tail
        self._previous_reason, self._previous_tail = segment.boundary_reason, []
        if hallucinated:
            self._strikes += 1
            if self._strikes >= _MAX_STRIKES:
                # The prompt itself may be feeding the loop; stay silent until real speech.
                self._history, self._prompt_enabled = "", False
            return None
        if not transcript.text:
            return None
        if follows_hard_cut:
            transcript = self._drop_repeated_words(segment, transcript, previous_tail)
            if not transcript.text:
                return None
        self._strikes = 0
        self._prompt_enabled = True
        self._previous_tail = [_normalise(w) for w in transcript.words[-_MAX_OVERLAP_WORDS:]]
        self._history = f"{self._history} {transcript.text}".strip()[-_PROMPT_CHARS:]
        return transcript

    @staticmethod
    def _drop_repeated_words(
        segment: SpeechSegment, transcript: TranscriptSegment, tail: list[str]
    ) -> TranscriptSegment:
        limit = segment.start_ms + _OVERLAP_WINDOW_MS
        lead = [_normalise(w) for w in transcript.words if w.start_ms <= limit]
        for count in range(min(len(tail), len(lead)), 0, -1):
            if tail[-count:] == lead[:count]:
                words = transcript.words[count:]
                return replace(transcript, words=words, text="".join(w.word for w in words).strip())
        return transcript

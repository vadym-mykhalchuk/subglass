"""Cuts the frame stream into utterances without splitting words."""

from __future__ import annotations

import uuid
from collections import deque
from dataclasses import dataclass

import numpy as np

from subglass.config.schema import VadConfig
from subglass.contracts.models import FRAME_MS, AudioFrame, BoundaryReason, Pcm, SpeechSegment
from subglass.vad.silero import SileroVadEngine

_SOFT_SPLIT_PROB = 0.40
_PAUSE = 160 // FRAME_MS  # shorter gaps are part of a word


@dataclass(slots=True)
class _Scored:
    pcm: Pcm
    prob: float


class VadChunker:
    """Hysteresis state machine. Every window is a whole number of 32 ms frames."""

    def __init__(self, config: VadConfig, engine: SileroVadEngine) -> None:
        self._engine = engine
        self._onset = config.onset_prob
        self._offset = config.offset_prob
        self._hangover = config.hangover_ms // FRAME_MS
        self._min_speech = config.min_speech_ms // FRAME_MS
        self._soft_pause = config.soft_pause_ms // FRAME_MS
        self._soft_max = config.soft_max_ms // FRAME_MS
        self._hard_max = config.hard_max_ms // FRAME_MS
        self._rms_window = config.hard_cap_rms_window_ms // FRAME_MS
        self._overlap = config.overlap_ms // FRAME_MS
        self._gate = config.partial_speech_gate_ms // FRAME_MS
        self._configured_cadence = self._cadence = round(config.partial_cadence_ms / FRAME_MS)
        self._preroll: deque[_Scored] = deque(maxlen=config.preroll_ms // FRAME_MS)
        self._buffer: list[_Scored] = []
        self._end_ms = 0
        self.speaking = False
        self._start_utterance([], preroll=0, continuation=False)

    def adjust_cadence(self, busy_ms: float) -> None:
        """Skip redundant drafts if the previous decode took longer than the cadence."""
        base = self._configured_cadence
        if base:
            self._cadence = max(base, min(38, round(busy_ms / FRAME_MS)))

    def push(self, frame: AudioFrame) -> list[SpeechSegment]:
        scored = _Scored(frame.pcm_f32, self._engine.score(frame.pcm_f32))
        self._end_ms = frame.timestamp_ms + FRAME_MS
        if not self.speaking:
            if scored.prob < self._onset:
                self._preroll.append(scored)
                return []
            preroll = list(self._preroll)
            self._preroll.clear()
            self.speaking = True
            self._start_utterance([*preroll, scored], preroll=len(preroll), continuation=False)
            return []

        self._append(scored)
        size = len(self._buffer)
        if self._silence_run >= self._hangover:
            return self._finish("vad_silence", self._silence_run)
        if size >= self._soft_max and self._soft_run >= self._soft_pause:
            return self._finish("max_duration_soft_split", self._soft_run)
        if size >= self._hard_max:
            return self._hard_cut()
        return self._partial()

    def flush(self) -> list[SpeechSegment]:
        """Emit whatever speech is active (stop or pause) and forget the audio history."""
        has_speech = self.speaking and self._voiced > 0
        segments = [self._segment(self._buffer, "flush_on_stop")] if has_speech else []
        self.speaking = False
        self._preroll.clear()
        self._engine.reset_state()
        return segments

    def _start_utterance(self, frames: list[_Scored], preroll: int, continuation: bool) -> None:
        self._buffer = []
        self._utterance_id = uuid.uuid4().hex
        self._revision = 0
        self._preroll_frames = preroll
        self._continuation = continuation
        self._voiced = self._silence_run = self._soft_run = 0
        self._last_partial = 0
        for i, scored in enumerate(frames):
            self._append(scored, count_voice=i >= preroll)

    def _append(self, scored: _Scored, count_voice: bool = True) -> None:
        self._buffer.append(scored)
        voiced = scored.prob >= self._offset
        self._voiced += voiced and count_voice
        self._silence_run = 0 if voiced else self._silence_run + 1
        self._soft_run = self._soft_run + 1 if scored.prob < _SOFT_SPLIT_PROB else 0

    def _finish(self, reason: BoundaryReason, quiet_tail: int) -> list[SpeechSegment]:
        # After a hard cut the tail of a real sentence may be short; it is speech, not a click.
        keep = self._voiced >= self._min_speech or (self._continuation and self._voiced > 0)
        segments = [self._segment(self._buffer, reason)] if keep else []
        # Only the quiet tail seeds the next preroll, so no spoken word is heard twice.
        self._preroll.extend(self._buffer[-quiet_tail:])
        self.speaking = False
        return segments

    def _hard_cut(self) -> list[SpeechSegment]:
        window = self._buffer[-self._rms_window :]
        energies = [float(np.mean(np.square(scored.pcm))) for scored in window]
        cut = len(self._buffer) - len(window) + int(np.argmin(energies))
        carried = self._buffer[cut - self._overlap :]
        # `end_ms` belongs to the last buffered frame; the emitted part ends at the cut.
        end_ms = self._end_ms - (len(self._buffer) - cut) * FRAME_MS
        segment = self._segment(self._buffer[:cut], "max_duration_hard_cap", end_ms)
        if any(scored.prob >= self._offset for scored in carried):
            self._start_utterance(carried, preroll=0, continuation=True)
        else:
            self.speaking = False
            self._preroll.extend(carried)
        return [segment]

    def _partial(self) -> list[SpeechSegment]:
        size = len(self._buffer)
        if not self._cadence or self._voiced <= self._gate:
            return []
        if self._silence_run:  # show the last words now, not when the phrase is known to be over
            due = self._silence_run == _PAUSE
        else:
            due = size - self._last_partial >= self._cadence
        if not due:
            return []
        self._last_partial = size
        return [self._segment(self._buffer, "interim_cadence")]

    def _segment(
        self, frames: list[_Scored], reason: BoundaryReason, end_ms: int | None = None
    ) -> SpeechSegment:
        self._revision += 1
        end = self._end_ms if end_ms is None else end_ms
        return SpeechSegment(
            segment_id=uuid.uuid4().hex,
            utterance_id=self._utterance_id,
            revision=self._revision,
            start_ms=end - len(frames) * FRAME_MS,
            end_ms=end,
            audio_f32=np.concatenate([scored.pcm for scored in frames]),
            is_partial=reason == "interim_cadence",
            boundary_reason=reason,
            preroll_ms=self._preroll_frames * FRAME_MS,
        )

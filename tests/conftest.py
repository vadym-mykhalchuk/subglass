from __future__ import annotations

import itertools
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest

from subglass.contracts.models import (
    FRAME_MS,
    FRAME_SAMPLES,
    AudioFrame,
    Pcm,
    PipelineHealthEvent,
    TranscriptSegment,
)


@pytest.fixture(autouse=True)
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """No test may touch the real user profile."""
    monkeypatch.setenv("SUBGLASS_CONFIG_DIR", str(tmp_path / "SubGlass"))
    return tmp_path / "SubGlass"


@pytest.fixture
def health() -> list[PipelineHealthEvent]:
    return []


class ScriptedVad:
    """Returns the probability the test wrote into the first sample of each frame."""

    resets = 0

    def score(self, pcm_f32: Pcm) -> float:
        return float(pcm_f32[0])

    def reset_state(self) -> None:
        self.resets += 1


FrameMaker = Callable[..., Iterator[AudioFrame]]


@pytest.fixture
def frames() -> FrameMaker:
    """`frames(prob, count, level)` yields frames with a running clock and sequence id."""
    counter = itertools.count()

    def make(prob: float, count: int, level: float = 0.1) -> Iterator[AudioFrame]:
        for _ in range(count):
            seq = next(counter)
            pcm = np.full(FRAME_SAMPLES, level, dtype=np.float32)
            pcm[0] = prob
            pcm[1] = seq / 10_000  # lets a test identify the frame inside a segment
            yield AudioFrame(seq, 1000 + seq * FRAME_MS, pcm, "test")

    return make


def transcript(text: str, **overrides: object) -> TranscriptSegment:
    values: dict[str, object] = {
        "segment_id": "s1",
        "utterance_id": "u1",
        "revision": 1,
        "segment_end_ms": 0,
        "is_final": True,
        "source_lang": "en",
        "text": text,
        "words": [],
        "asr_latency_ms": 1.0,
        "avg_logprob": -0.2,
        "no_speech_prob": 0.01,
        "compression_ratio": 1.2,
    }
    return TranscriptSegment(**(values | overrides))  # type: ignore[arg-type]

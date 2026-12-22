import numpy as np
import pytest

from subglass.config.schema import VadConfig
from subglass.contracts.models import SpeechSegment
from subglass.vad.chunker import VadChunker
from tests.conftest import FrameMaker, ScriptedVad


def chunker(cadence: int = 0) -> VadChunker:
    return VadChunker(VadConfig(partial_cadence_ms=cadence), ScriptedVad())


def run(target: VadChunker, *streams) -> list[SpeechSegment]:
    return [segment for stream in streams for frame in stream for segment in target.push(frame)]


def frame_ids(segment: SpeechSegment) -> list[int]:
    return [round(float(v) * 10_000) for v in segment.audio_f32.reshape(-1, 512)[:, 1]]


def test_phrase_has_preroll_and_hangover(frames: FrameMaker) -> None:
    (segment,) = run(chunker(), frames(0, 30), frames(0.9, 40), frames(0, 30))
    assert segment.boundary_reason == "vad_silence"
    assert frame_ids(segment) == list(range(20, 85))  # 10 preroll + 40 voiced + 15 hangover
    assert segment.duration_ms == 65 * 32 == len(segment.audio_f32) / 16
    assert segment.end_ms == 1000 + 85 * 32
    assert not segment.is_partial and segment.revision == 1


@pytest.mark.parametrize(("voiced", "expected"), [(8, 0), (10, 0), (11, 1)])
def test_short_bursts_are_dropped(frames: FrameMaker, voiced: int, expected: int) -> None:
    segments = run(chunker(), frames(0, 10), frames(0.9, voiced), frames(0, 15))
    assert len(segments) == expected


def test_hysteresis_bridges_breathy_speech(frames: FrameMaker) -> None:
    stream = (frames(0.9, 20), frames(0.36, 20), frames(0.2, 9), frames(0.4, 5), frames(0, 15))
    (segment,) = run(chunker(), *stream)
    assert len(frame_ids(segment)) == 20 + 20 + 9 + 5 + 15


def test_thinking_pause_does_not_split_the_sentence(frames: FrameMaker) -> None:
    # "So it fills it with ... its own data" in a real talk: about 400 ms of silence.
    (segment,) = run(chunker(), frames(0.9, 20), frames(0, 13), frames(0.9, 20), frames(0, 15))
    assert len(frame_ids(segment)) == 20 + 13 + 20 + 15


def test_soft_split_at_clause_pause(frames: FrameMaker) -> None:
    target = chunker()
    assert run(target, frames(0.9, 100), frames(0.38, 4), frames(0.9, 90)) == []
    (first,) = run(target, frames(0.38, 4))
    assert first.boundary_reason == "max_duration_soft_split"
    assert first.duration_ms >= 6016
    (second,) = run(target, frames(0.9, 20), frames(0, 15))
    # Only the pause itself may be shared between neighbours, never a voiced frame.
    assert set(frame_ids(first)) & set(frame_ids(second)) == set(frame_ids(first)[-4:])


def test_hard_cap_cuts_at_quietest_frame_and_carries_overlap(frames: FrameMaker) -> None:
    target = chunker()
    segments = run(
        target, frames(0, 10), frames(0.9, 355), frames(0.9, 1, level=0.001), frames(0.9, 9)
    )
    (first,) = segments
    assert first.boundary_reason == "max_duration_hard_cap"
    assert first.duration_ms <= 12_000
    assert frame_ids(first)[-1] == 364  # the quiet frame 365 starts the next part
    assert first.end_ms == 1000 + 365 * 32
    assert target.speaking
    (second,) = run(target, frames(0.9, 5), frames(0, 15))
    assert second.preroll_ms == 0
    assert second.utterance_id != first.utterance_id
    assert second.revision == 1
    assert frame_ids(second)[:6] == frame_ids(first)[-6:]
    np.testing.assert_array_equal(second.audio_f32[:3072], first.audio_f32[-3072:])


def test_twenty_seconds_of_speech_lose_nothing(frames: FrameMaker) -> None:
    target = chunker()
    segments = run(target, frames(0.9, 625), frames(0, 10))
    assert [s.boundary_reason for s in segments] == [
        "max_duration_hard_cap",
        "max_duration_soft_split",
    ]
    assert all(s.duration_ms <= 12_000 for s in segments)
    assert {i for s in segments for i in frame_ids(s)} == set(range(629))


def test_sentence_ending_right_after_hard_cap_is_kept(frames: FrameMaker) -> None:
    # The voiced rest is shorter than min_speech_ms but it is the end of a real sentence.
    segments = run(
        chunker(), frames(0.9, 374), frames(0.9, 1, level=0.0001), frames(0.9, 1), frames(0, 15)
    )
    assert [s.boundary_reason for s in segments] == ["max_duration_hard_cap", "vad_silence"]


def test_hard_cap_in_silence_returns_to_silence(frames: FrameMaker) -> None:
    config = VadConfig(hangover_ms=1600, soft_max_ms=16000, partial_cadence_ms=0)
    target = VadChunker(config, ScriptedVad())
    (segment,) = run(target, frames(0.9, 345), frames(0, 30))
    assert segment.boundary_reason == "max_duration_hard_cap"
    assert not target.speaking


def test_partials_share_the_utterance_and_grow(frames: FrameMaker) -> None:
    segments = run(chunker(cadence=500), frames(0.9, 60), frames(0, 15))
    *partials, final = segments
    assert len(partials) == 4  # three while speaking, one as soon as the speaker pauses
    assert all(p.is_partial and p.boundary_reason == "interim_cadence" for p in partials)
    assert partials[0].duration_ms > 608
    assert final.end_ms - partials[-1].end_ms == 10 * 32
    assert {s.utterance_id for s in segments} == {final.utterance_id}
    assert [s.revision for s in segments] == [1, 2, 3, 4, 5]
    assert not final.is_partial


def test_flush(frames: FrameMaker) -> None:
    target = chunker()
    assert target.flush() == []
    run(target, frames(0.9, 5))
    (segment,) = target.flush()
    assert segment.boundary_reason == "flush_on_stop"
    assert target.flush() == []
    assert run(target, frames(0, 20)) == []

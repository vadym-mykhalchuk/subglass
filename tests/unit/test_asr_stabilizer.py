import numpy as np
import pytest

from subglass.asr.stabilizer import AsrStabilizer
from subglass.contracts.models import BoundaryReason, SpeechSegment, TranscriptSegment, WordTiming
from tests.conftest import transcript


def segment(reason: BoundaryReason = "vad_silence", start: int = 0) -> SpeechSegment:
    return SpeechSegment("s", "u", 1, start, start + 1000, np.zeros(1), False, reason)


def spoken(text: str, start: int = 0, step: int = 100, **overrides: object) -> TranscriptSegment:
    words = [
        WordTiming(f" {w}", start + i * step, start + (i + 1) * step, 0.9)
        for i, w in enumerate(text.split())
    ]
    return transcript(text, words=words, **overrides)


def test_word_heard_twice_across_a_hard_cut_is_removed() -> None:
    stabilizer = AsrStabilizer()
    stabilizer.process(segment("max_duration_hard_cap"), spoken("we use a distributed lock,"))
    result = stabilizer.process(segment(start=5000), spoken("Lock across nodes", start=5000))
    assert result is not None
    assert result.text == "across nodes"
    assert [w.word for w in result.words] == [" across", " nodes"]


def test_several_repeated_words() -> None:
    stabilizer = AsrStabilizer()
    stabilizer.process(segment("max_duration_hard_cap"), spoken("this is the event loop"))
    result = stabilizer.process(segment(start=0), spoken("event loop runs", step=100))
    assert result is not None and result.text == "runs"


@pytest.mark.parametrize("reason", ["vad_silence", "max_duration_soft_split"])
def test_intended_repetition_survives_normal_pauses(reason: BoundaryReason) -> None:
    stabilizer = AsrStabilizer()
    stabilizer.process(segment(reason), spoken("no, wait"))
    result = stabilizer.process(segment(), spoken("wait for it"))
    assert result is not None and result.text == "wait for it"


def test_late_word_is_not_part_of_the_overlap() -> None:
    stabilizer = AsrStabilizer()
    stabilizer.process(segment("max_duration_hard_cap"), spoken("wait"))
    result = stabilizer.process(segment(start=0), spoken("wait again", start=257))
    assert result is not None and result.text == "wait again"


def test_segment_with_only_repeated_words_disappears() -> None:
    stabilizer = AsrStabilizer()
    stabilizer.process(segment("max_duration_hard_cap"), spoken("the lock"))
    assert stabilizer.process(segment(), spoken("lock")) is None


@pytest.mark.parametrize(
    "bad", [{"no_speech_prob": 0.66}, {"avg_logprob": -1.01}, {"compression_ratio": 2.41}]
)
def test_second_hallucination_in_a_row_resets_the_prompt(bad: dict[str, float]) -> None:
    stabilizer = AsrStabilizer("closure, mutex")
    stabilizer.process(segment(), spoken("a real sentence"))
    assert stabilizer.initial_prompt == "closure, mutex a real sentence"
    assert stabilizer.process(segment(), spoken("Thank you", **bad)) is None
    assert stabilizer.initial_prompt != ""
    assert stabilizer.process(segment(), spoken("Thank you", **bad)) is None
    assert stabilizer.initial_prompt == ""
    stabilizer.process(segment(), spoken("speech again"))
    assert stabilizer.initial_prompt == "closure, mutex speech again"


def test_good_segment_between_hallucinations_clears_the_strike() -> None:
    stabilizer = AsrStabilizer("hint")
    for text, probability in [("x", 0.9), ("fine", 0.1), ("x", 0.9)]:
        stabilizer.process(segment(), spoken(text, no_speech_prob=probability))
    assert stabilizer.initial_prompt == "hint fine"


def test_partials_do_not_touch_history() -> None:
    stabilizer = AsrStabilizer()
    partial = spoken("half a sen", is_final=False)
    assert stabilizer.process(segment("interim_cadence"), partial) == partial
    noisy = spoken("x", is_final=False, no_speech_prob=0.9)
    assert stabilizer.process(segment("interim_cadence"), noisy) is None
    assert stabilizer.process(segment(), transcript("")) is None
    assert stabilizer.initial_prompt == ""


def test_history_is_limited() -> None:
    stabilizer = AsrStabilizer()
    for _ in range(20):
        stabilizer.process(segment(), spoken("a fairly long sentence about databases"))
    assert len(stabilizer.initial_prompt) <= 200

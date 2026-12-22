import queue
import threading
from typing import Any

import numpy as np
import pytest

from subglass.contracts.models import (
    AudioFrame,
    PipelineHealthEvent,
    SpeechSegment,
    TranslationSegment,
)
from subglass.pipeline.queues import (
    AudioFrameQueue,
    RenderQueue,
    TranscriptQueue,
    VadSegmentQueue,
)
from tests.conftest import transcript


def speech(name: str, partial: bool = False, revision: int = 1) -> SpeechSegment:
    reason = "interim_cadence" if partial else "vad_silence"
    return SpeechSegment(name, name, revision, 0, 32, np.zeros(1), partial, reason)


def translation(name: str, revision: int = 1, final: bool = True) -> TranslationSegment:
    return TranslationSegment(
        name, name, revision, 0, final, "en", "uk", "s", "t", [], 0.0, 0.0, "mock"
    )


def drain(target: Any) -> list[Any]:
    items = []
    while target.qsize():
        items.append(target.get(0))
    return items


def test_audio_queue_drops_the_oldest_frame(health: list[PipelineHealthEvent]) -> None:
    frames = AudioFrameQueue(health.append)
    for i in range(103):
        frames.put(AudioFrame(i, 0, np.zeros(1), "d"))
    assert [e.code for e in health] == ["AUDIO_QUEUE_DROP"] * 3
    frames.put(None)
    items = drain(frames)
    assert [f.seq_id for f in items[:-1]] == list(range(3, 103))
    assert items[-1] is None


def test_vad_queue_blocks_partials_between_the_watermarks() -> None:
    segments = VadSegmentQueue()
    for i in range(9):
        segments.put(speech(f"f{i}"))
    segments.put(speech("p", partial=True))
    assert segments.qsize() == 9
    for _ in range(4):
        segments.get()
    segments.put(speech("p", partial=True))
    assert segments.qsize() == 5  # still above the lower watermark
    segments.get()
    segments.put(speech("p", partial=True))
    assert segments.qsize() == 5  # depth 4: partials are welcome again


def test_full_vad_queue_evicts_partials_first(health: list[PipelineHealthEvent]) -> None:
    segments = VadSegmentQueue(health.append)
    segments.put(speech("f0"))
    segments.put(speech("p", partial=True))
    for i in range(1, 15):
        segments.put(speech(f"f{i}"))
    assert segments.qsize() == 16 and health == []
    segments.put(speech("f15"))
    segments.put(speech("f16"))
    assert [e.code for e in health] == ["VAD_QUEUE_DROP"] * 2
    assert [s.segment_id for s in drain(segments)] == [f"f{i}" for i in range(1, 17)]


def test_newer_revision_replaces_a_waiting_partial() -> None:
    segments = VadSegmentQueue()
    segments.put(speech("u", partial=True, revision=1))
    segments.put(speech("other", partial=True))
    segments.put(speech("u", revision=2))
    assert [(s.utterance_id, s.revision) for s in drain(segments)] == [("other", 1), ("u", 2)]


def test_transcript_queue_skips_partials_under_backlog() -> None:
    transcripts = TranscriptQueue()
    transcripts.put(transcript("early", utterance_id="draft", is_final=False))
    for i in range(16):
        transcripts.put(transcript(str(i)))
    assert transcripts.get().text == "0"
    transcripts.put(transcript("late", is_final=False))
    assert transcripts.qsize() == 16
    assert [t.text for t in drain(transcripts)][-1] == "late"  # no backlog, nothing skipped


def test_transcript_queue_coalesces_drafts_before_mt() -> None:
    transcripts = TranscriptQueue()
    transcripts.put(transcript("a", utterance_id="a", revision=1, is_final=False))
    transcripts.put(transcript("b", utterance_id="b", revision=1, is_final=False))
    transcripts.put(transcript("a2", utterance_id="a", revision=2, is_final=False))
    assert transcripts.qsize() == 2
    transcripts.put(transcript("a3", utterance_id="a", revision=3))
    assert [t.text for t in drain(transcripts)] == ["b", "a3"]


@pytest.mark.parametrize("kind", ["transcript", "render"])
def test_draft_never_displaces_a_full_queue_of_finals(kind: str) -> None:
    target: Any = TranscriptQueue() if kind == "transcript" else RenderQueue()
    for i in range(target.maxsize):
        if kind == "transcript":
            target.put(transcript(str(i), utterance_id=str(i)))
        else:
            target.put(translation(str(i)))
    if kind == "transcript":
        target.put(transcript("next", utterance_id="other", is_final=False))
    else:
        target.put(translation("other", final=False))
    target.put(None)
    items = drain(target)
    assert items[-1] is None
    assert [item.utterance_id for item in items[:-1]] == [str(i) for i in range(target.maxsize)]


def test_full_transcript_queue_keeps_finals() -> None:
    transcripts = TranscriptQueue()
    transcripts.put(transcript("first"))
    transcripts.put(transcript("partial", is_final=False))
    for i in range(31):
        transcripts.put(transcript(str(i)))
    assert transcripts.qsize() == 32
    assert transcripts.get().text == "first"


def test_render_queue_coalesces_partials() -> None:
    renders = RenderQueue()
    renders.put(translation("a", 1, final=False))
    renders.put(translation("b", 1, final=False))
    renders.put(translation("a", 2, final=False))
    renders.put(translation("a", 3))
    assert [(t.utterance_id, t.revision) for t in drain(renders)] == [("b", 1), ("a", 3)]
    for i in range(40):
        renders.put(translation(str(i)))
    assert renders.qsize() == 32


def test_get_waits_and_times_out() -> None:
    renders = RenderQueue()
    with pytest.raises(queue.Empty):
        renders.get(0.01)
    threading.Timer(0.05, lambda: renders.put(translation("x"))).start()
    item = renders.get(2)
    assert item is not None and item.segment_id == "x"

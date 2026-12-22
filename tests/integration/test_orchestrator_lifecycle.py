import time

import pytest

from benchmarks.fakes import ManualCapture
from subglass.config.schema import VadConfig
from subglass.contracts.models import FRAME_MS, SpeechSegment, TranscriptSegment
from subglass.glossary.loader import GlossaryEntry
from subglass.mt.service import GlossaryTranslationService
from subglass.pipeline.orchestrator import Pipeline
from subglass.vad.chunker import VadChunker
from tests.conftest import FrameMaker, ScriptedVad, transcript

pytestmark = pytest.mark.integration
PAUSE = VadConfig().hangover_ms // FRAME_MS  # silent frames that end a sentence


class FakeAsr:
    model_id = "fake"

    def __init__(self) -> None:
        self.warm = False
        self.delay = 0.0
        self.error: Exception | None = None
        self.segments: list[SpeechSegment] = []

    def warmup(self) -> None:
        self.warm = True

    def transcribe(self, segment: SpeechSegment, initial_prompt: str = "") -> TranscriptSegment:
        self.segments.append(segment)
        time.sleep(self.delay)
        if self.error:
            raise self.error
        return transcript(
            f"part {len(self.segments)}",
            utterance_id=segment.utterance_id,
            revision=segment.revision,
            is_final=not segment.is_partial,
            segment_end_ms=segment.end_ms,
        )


class Upper:
    provider_id = "upper"
    sentinel_style = "nmt_token"
    fail = False

    def translate(self, text: str, source_lang: str, target_lang: str) -> str:
        if self.fail:
            raise RuntimeError("model crashed")
        return text.upper()


class NoGlossary:
    def entries(self) -> dict[str, GlossaryEntry]:
        return {}


class Rig:
    def __init__(self) -> None:
        self.asr = FakeAsr()
        self.mt = Upper()
        self.pipeline = Pipeline(
            ManualCapture,
            VadChunker(VadConfig(partial_cadence_ms=0), ScriptedVad()),
            self.asr,
            GlossaryTranslationService(NoGlossary(), self.mt, "uk"),  # type: ignore[arg-type]
        )

    @property
    def capture(self) -> ManualCapture:
        return self.pipeline._capture  # type: ignore[return-value]

    def play(self, *streams) -> None:
        for stream in streams:
            for frame in stream:
                while self.pipeline.audio_queue.qsize() > 50:
                    time.sleep(0.001)
                self.capture.emit(frame)

    def wait_until_heard(self) -> None:
        deadline = time.monotonic() + 3
        while not self.asr.segments:
            assert time.monotonic() < deadline, "no sentence reached speech recognition"
            time.sleep(0.01)

    def subtitle(self) -> str:
        item = self.pipeline.render_queue.get(3)
        assert item is not None
        return item.translated_text


@pytest.fixture
def rig():
    rig = Rig()
    yield rig
    rig.pipeline.stop()


def test_full_lifecycle(rig: Rig, frames: FrameMaker) -> None:
    pipeline = rig.pipeline
    assert pipeline.status == "error"  # nothing runs yet
    pipeline.start()
    assert rig.asr.warm
    assert pipeline.status == "listening"
    rig.play(frames(0.9, 20), frames(0, PAUSE))
    assert rig.subtitle() == "PART 1"

    rig.play(frames(0.9, 20))
    pipeline.pause()
    assert pipeline.status == "paused"
    assert rig.subtitle() == "PART 2"  # the sentence under way is finished, not lost
    assert rig.asr.segments[-1].boundary_reason == "flush_on_stop"
    pipeline.resume()
    assert pipeline.status == "listening"

    rig.play(frames(0.9, 20))
    started = time.monotonic()
    assert pipeline.stop()
    assert time.monotonic() - started <= 2.0
    assert rig.asr.segments[-1].boundary_reason == "flush_on_stop"
    assert rig.subtitle() == "PART 3"
    assert all(not thread.is_alive() for thread in pipeline.threads)
    assert pipeline.stop()  # harmless when repeated
    assert pipeline.metrics.snapshot()["end_to_end"]["count"] == 3


def test_stop_respects_the_drain_budget(rig: Rig, frames: FrameMaker) -> None:
    rig.pipeline.start()
    rig.asr.delay = 0.3
    for _ in range(12):
        rig.play(frames(0.9, 12), frames(0, PAUSE))
    started = time.monotonic()
    assert rig.pipeline.stop()
    assert time.monotonic() - started <= 2.0
    assert len(rig.asr.segments) < 12


def test_stop_does_not_wait_for_a_stuck_model(rig: Rig, frames: FrameMaker) -> None:
    rig.pipeline.start()
    rig.asr.delay = 3.0
    rig.play(frames(0.9, 20), frames(0, PAUSE))
    rig.wait_until_heard()
    started = time.monotonic()
    assert not rig.pipeline.stop()
    assert time.monotonic() - started <= 2.1


def test_status_follows_capture_and_asr(rig: Rig) -> None:
    rig.pipeline.start()
    for state in ("reconnecting", "error", "listening"):
        rig.capture.state = state
        assert rig.pipeline.status == state
    rig.asr.degraded = True  # type: ignore[attr-defined]
    assert rig.pipeline.status == "degraded"


def test_one_failed_segment_does_not_stop_the_stream(rig: Rig, frames: FrameMaker) -> None:
    rig.pipeline.start()
    rig.asr.error = RuntimeError("decode failed")
    rig.play(frames(0.9, 20), frames(0, PAUSE))
    rig.wait_until_heard()
    time.sleep(0.05)
    rig.asr.error = None
    rig.play(frames(0.9, 20), frames(0, PAUSE))
    assert rig.subtitle() == "PART 2"


def test_failed_translation_shows_the_original(rig: Rig, frames: FrameMaker) -> None:
    rig.pipeline.start()
    rig.mt.fail = True
    rig.play(frames(0.9, 20), frames(0, PAUSE))
    assert rig.subtitle() == "part 1"


def test_gpu_failure_switches_partials_off(rig: Rig, frames: FrameMaker) -> None:
    rig.pipeline._chunker.partial_cadence_ms = 500
    rig.asr.degraded = True  # type: ignore[attr-defined]
    rig.pipeline.start()
    rig.play(frames(0.9, 20), frames(0, PAUSE))
    rig.subtitle()
    assert rig.pipeline._chunker.partial_cadence_ms == 0

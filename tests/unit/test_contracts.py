import numpy as np

from subglass.contracts.models import PipelineHealthEvent, SpeechSegment, now_ms


def test_speech_segment_duration() -> None:
    segment = SpeechSegment("s", "u", 1, 100, 612, np.zeros(8192, np.float32), False, "vad_silence")
    assert segment.duration_ms == 512
    assert segment.preroll_ms == 320


def test_health_event_is_stamped_with_the_monotonic_clock() -> None:
    before = now_ms()
    event = PipelineHealthEvent("asr", "warning", "VRAM_PRESSURE_DEGRADE", "m")
    assert before <= event.timestamp_ms <= now_ms()
    assert event.metrics == {}

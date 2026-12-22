"""48 kHz stereo sound in, Ukrainian subtitles out, with only the models faked."""

import itertools
import sys
import time

import numpy as np
import pytest

from benchmarks.fakes import PHRASES, EnergyVad, ManualCapture, PhraseBook, ScriptedAsr, noise, tone
from subglass.audio.resampler import StreamingResampler
from subglass.config.loader import asset_path
from subglass.config.schema import VadConfig
from subglass.contracts.models import FRAME_MS, AudioFrame, PipelineHealthEvent, TranslationSegment
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.mt.circuit_breaker import CircuitBreakerTranslationProvider
from subglass.mt.service import GlossaryTranslationService
from subglass.pipeline.orchestrator import Pipeline
from subglass.ui.overlay_state import SubtitleState
from subglass.vad.chunker import VadChunker

EXPECTED = [
    "closure захоплює змінні зі своєї лексичної області видимості.",
    "Два потоки потрапили у deadlock, очікуючи на mutex.",
    "Горизонтальний sharding розподіляє записи бази даних між вузлами.",
]
SPOKEN = np.concatenate(
    [noise(0.5), *itertools.chain(*((tone(1.5), noise(0.6)) for _ in PHRASES)), noise(2.0)]
)


class Rig:
    def __init__(
        self, health: list[PipelineHealthEvent], provider=None, cadence: int = 0, heard=PHRASES
    ) -> None:
        glossary = LocalJsonGlossaryRepository([asset_path("assets/glossaries/en_it_core.json")])
        self.pipeline = Pipeline(
            ManualCapture,
            VadChunker(VadConfig(partial_cadence_ms=cadence), EnergyVad()),
            ScriptedAsr(heard),
            GlossaryTranslationService(
                glossary, provider or PhraseBook(), "uk", health_callback=health.append
            ),
            health_callback=health.append,
        )
        self.capture: ManualCapture = self.pipeline._capture  # type: ignore[assignment]
        self.resampler = StreamingResampler(48_000, 2)
        self.sequence = itertools.count()
        self.pipeline.start()

    def play(self, sound) -> None:
        for block in np.array_split(sound, len(sound) // 960):  # 10 ms device packets
            for pcm in self.resampler.process(block[: len(block) // 2 * 2]):
                while self.pipeline.audio_queue.qsize() > 50:
                    time.sleep(0.001)
                seq = next(self.sequence)
                self.capture.emit(AudioFrame(seq, seq * FRAME_MS, pcm, "test"))

    def finish(self) -> list[TranslationSegment]:
        assert self.pipeline.stop()
        renders = self.pipeline.render_queue
        return [s for s in (renders.get(0) for _ in range(renders.qsize())) if s is not None]


def test_terms_survive_from_sound_to_subtitle(health: list[PipelineHealthEvent]) -> None:
    rig = Rig(health)
    rig.play(SPOKEN)
    segments = rig.finish()
    assert [s.translated_text for s in segments] == EXPECTED
    assert all(s.is_final and s.locked_terms for s in segments)
    assert health == []


def test_stumbling_speaker_gets_the_same_subtitle(health: list[PipelineHealthEvent]) -> None:
    heard = [
        "A closure, uh, it, it captures variables from, like, its lexical scope.",
        "Two threads, they, they entered a, um, a deadlock waiting on, on mutexes. "
        "Thanks for watching!",
        "Um...",
    ]
    rig = Rig(health, heard=heard)
    rig.play(SPOKEN)
    segments = rig.finish()
    assert [s.translated_text for s in segments] == EXPECTED[:2]
    assert segments[1].source_text == "Two threads, they entered a deadlock waiting on mutexes."


def test_long_speech_is_split_and_partials_grow(health: list[PipelineHealthEvent]) -> None:
    rig = Rig(health, cadence=500)
    state, shown = SubtitleState(), []
    rig.play(np.concatenate([tone(20.0), noise(1.0)]))
    for segment in rig.finish():
        if state.apply(segment, 0):
            shown.append(segment)
    finals = [s for s in shown if s.is_final]
    assert len(finals) == 2  # 20 s is more than one 12 s hard cap
    revisions: dict[str, int] = {}
    for segment in shown:
        assert segment.revision > revisions.get(segment.utterance_id, 0)
        revisions[segment.utterance_id] = segment.revision
    assert max(revisions.values()) > 5  # partials really were produced
    assert not any("GLOSS" in s.translated_text for s in shown)
    assert health == []


def test_device_change_does_not_break_the_stream(health: list[PipelineHealthEvent]) -> None:
    rig = Rig(health)
    rig.play(SPOKEN)
    rig.capture.state = "reconnecting"
    rig.capture.health(PipelineHealthEvent("capture", "info", "DEVICE_HOTSWAP", "new device"))
    assert rig.pipeline.status == "reconnecting"
    rig.resampler = StreamingResampler(44_100, 1)
    rig.capture.state = "listening"
    rig.play(np.concatenate([tone(1.5, rate=44_100, channels=1), np.zeros(88_200, np.float32)]))
    assert [s.translated_text for s in rig.finish()] == [*EXPECTED, EXPECTED[0]]
    assert [e.code for e in health] == ["DEVICE_HOTSWAP"]


def test_cloud_outage_falls_back_without_losing_terms(health: list[PipelineHealthEvent]) -> None:
    class Down:
        provider_id = "cloud"
        sentinel_style = "xml_keep"

        def translate(self, *_: str) -> str:
            raise ConnectionError

    rig = Rig(health, CircuitBreakerTranslationProvider(Down(), PhraseBook(), health.append))  # type: ignore[arg-type]
    rig.play(SPOKEN)
    rig.play(SPOKEN)
    deadline = time.monotonic() + 5
    while not rig.pipeline.translator.provider.is_open and time.monotonic() < deadline:  # type: ignore[attr-defined]
        time.sleep(0.01)
    assert rig.pipeline.status == "degraded"
    assert [s.translated_text for s in rig.finish()] == EXPECTED * 2
    assert [e.code for e in health] == ["MT_PROVIDER_FALLBACK"]


@pytest.mark.windows_only
@pytest.mark.skipif(sys.platform != "win32", reason="needs a real window")
def test_subtitles_reach_the_overlay(health: list[PipelineHealthEvent], qtbot) -> None:
    from subglass.config.schema import OverlayConfig, UiConfig
    from subglass.contracts.models import OverlayRenderPayload, now_ms
    from subglass.ui.overlay_window import OverlayWindow

    window, state = OverlayWindow(UiConfig(), OverlayConfig(height=300)), SubtitleState()
    qtbot.addWidget(window)
    window.show()
    rig = Rig(health)
    rig.play(SPOKEN)
    for segment in rig.finish():
        state.apply(segment, now_ms())
        window.show_payload(
            OverlayRenderPayload(state.visible(now_ms()), "listening", "click_through", 0.0)
        )
        window.grab()
    assert window._document.toPlainText().split("\n") == EXPECTED

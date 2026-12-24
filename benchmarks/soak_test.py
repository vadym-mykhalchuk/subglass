"""Stability run: memory, queue depth and thread health over a long session.

`--fast` pushes hours of synthetic audio through the real pipeline as fast as it goes.
`--hours N` captures whatever this computer plays, with the real models, in real time.
"""

from __future__ import annotations

import argparse
import gc
import sys
import threading
import time
import tracemalloc

import psutil
from fakes import EnergyVad, ManualCapture, PhraseBook, ScriptedAsr, noise, tone

from subglass.audio.resampler import StreamingResampler
from subglass.config.loader import asset_path, load_config
from subglass.config.schema import VadConfig
from subglass.contracts.models import FRAME_MS, AudioFrame
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.mt.service import GlossaryTranslationService
from subglass.observability.metrics import MetricsRegistry
from subglass.pipeline.orchestrator import Pipeline
from subglass.ui.overlay_state import SubtitleState
from subglass.vad.chunker import VadChunker

MAX_DRIFT = 0.05
FAST_FRAMES = 150_000  # 80 minutes of audio; bounded buffers stop growing after about 75 000
DROP_CODES = ("AUDIO_QUEUE_DROP", "VAD_QUEUE_DROP")


class Watcher:
    """Renders subtitles like the UI does and remembers the deepest queues."""

    def __init__(self, pipeline: Pipeline) -> None:
        self.pipeline = pipeline
        self.state = SubtitleState()
        self.subtitles = 0
        self.clock_ms = 0
        self.deepest: dict[str, int] = {}

    def tick(self) -> None:
        for name in ("audio_queue", "vad_queue", "transcript_queue", "render_queue"):
            depth = getattr(self.pipeline, name).qsize()
            self.deepest[name] = max(depth, self.deepest.get(name, 0))
        while self.pipeline.render_queue.qsize():
            segment = self.pipeline.render_queue.get(0)
            if segment is not None and self.state.apply(segment, self.clock_ms):
                self.subtitles += 1
                assert "GLOSS" not in segment.translated_text


def fast(frames: int) -> list[str]:
    glossary = LocalJsonGlossaryRepository([asset_path("assets/glossaries/en_it_core.json")])
    pipeline = Pipeline(
        ManualCapture,
        VadChunker(VadConfig(), EnergyVad()),
        ScriptedAsr(),
        GlossaryTranslationService(glossary, PhraseBook(), "uk"),
        metrics=MetricsRegistry(window=100),  # small enough to be full before the first reading
    )
    capture = pipeline._capture
    assert isinstance(capture, ManualCapture)
    resampler = StreamingResampler(48_000, 2)
    pattern = [
        f
        for part in (tone(2.0), noise(0.6), tone(14.0), noise(1.4))
        for f in resampler.process(part)
    ]
    watcher = Watcher(pipeline)
    pipeline.start()
    tracemalloc.start()
    # Both measurements happen in the same silence of the pattern, when no sentence is buffered.
    frames -= frames % len(pattern)
    baseline, warm_at = 0, frames // len(pattern) * 3 // 5 * len(pattern)
    for i in range(frames):
        if i == warm_at:  # every bounded buffer has been full by now
            baseline = _settled(pipeline)
        while pipeline.audio_queue.qsize() > 50:
            time.sleep(0.0005)
        capture.emit(AudioFrame(i, i * FRAME_MS, pattern[i % len(pattern)], "soak"))
        if i % 25 == 0:
            watcher.clock_ms = i * FRAME_MS
            watcher.tick()
    final = _settled(pipeline)
    tracemalloc.stop()
    print(f"{frames} frames = {frames * FRAME_MS / 3_600_000:.1f} h of audio")
    print(f"python heap: {baseline / 1024:.0f} KiB -> {final / 1024:.0f} KiB")
    return _verdict(pipeline, watcher, baseline, final)


def _settled(pipeline: Pipeline) -> int:
    while pipeline.audio_queue.qsize() or pipeline.vad_queue.qsize():
        time.sleep(0.01)
    gc.collect()
    return tracemalloc.get_traced_memory()[0]


def real_time(hours: float) -> list[str]:
    from subglass.pipeline.factory import PipelineFactory

    pipeline = PipelineFactory(load_config(), lambda e: print(e.code, e.message), print).pipeline()
    watcher, process = Watcher(pipeline), psutil.Process()
    pipeline.start()
    started, baseline = time.monotonic(), 0
    while (elapsed := time.monotonic() - started) < hours * 3600:
        time.sleep(0.5)
        watcher.clock_ms = round(elapsed * 1000)
        watcher.tick()
        if not baseline and elapsed > hours * 3600 * 0.2:
            baseline = process.memory_info().rss
    final = process.memory_info().rss
    print(f"rss: {baseline / 2**20:.0f} MB -> {final / 2**20:.0f} MB")
    return _verdict(pipeline, watcher, baseline, final)


def _verdict(pipeline: Pipeline, watcher: Watcher, baseline: int, final: int) -> list[str]:
    problems = []
    if final > baseline * (1 + MAX_DRIFT):
        problems.append(f"memory grew by {final / baseline - 1:.1%}")
    problems += [f"{t.name} died" for t in pipeline.threads if not t.is_alive()]  # type: ignore
    counters = pipeline.metrics.counters()
    problems += [f"{code} x{counters[code]}" for code in DROP_CODES if counters.get(code)]
    if not pipeline.stop():
        problems.append("a thread did not stop")
    alive = [t.name for t in threading.enumerate() if t.name.endswith(("Thread", "Worker"))]
    problems += [f"{name} leaked" for name in alive if name != "MainThread"]
    print(f"subtitles: {watcher.subtitles}, deepest queues: {watcher.deepest}")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fast", action="store_true", help="synthetic audio, under a minute")
    mode.add_argument("--hours", type=float, help="real capture and models for this long")
    args = parser.parse_args()
    problems = real_time(args.hours) if args.hours else fast(FAST_FRAMES)
    print("PASS" if not problems else "FAIL: " + "; ".join(problems))
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main())

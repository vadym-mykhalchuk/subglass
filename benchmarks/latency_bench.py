"""Per-stage latency of the pipeline: `uv run python benchmarks/latency_bench.py --profile cpu`.

Real runs speak test sentences with the Windows English voice, so nothing has to be recorded.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import psutil
from fakes import EnergyVad, PhraseBook, ScriptedAsr, tone

from subglass.asr.faster_whisper import FasterWhisperProvider
from subglass.audio.resampler import StreamingResampler
from subglass.config.loader import asset_path
from subglass.config.models_store import SILERO, ModelsStore, asr_model_ids, mt_model_id
from subglass.config.schema import SubGlassConfig, VadConfig
from subglass.contracts.models import (
    OverlayRenderPayload,
    Pcm,
    RenderedUtterance,
    SpeechSegment,
    now_ms,
)
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.mt.ctranslate2_local import CTranslate2Translator
from subglass.mt.service import GlossaryTranslationService
from subglass.observability.metrics import MetricsRegistry
from subglass.vad.silero import OnnxSileroVad

RATE, CHANNELS = 48_000, 2
HANGOVER_MS = VadConfig().hangover_ms
CLIPS = {
    "short 1-3 s": "The event loop is blocked by a deadlock.",
    "long 6-12 s": (
        "Two threads entered a deadlock waiting on mutexes, and because nobody had set a timeout "
        "on the lock, the whole service simply stopped answering until we restarted it."
    ),
}


def speak(text: str) -> Pcm:
    """48 kHz interleaved stereo from the Windows speech engine."""
    from comtypes.client import CreateObject

    voice, stream = CreateObject("SAPI.SpVoice"), CreateObject("SAPI.SpMemoryStream")
    english = voice.GetVoices("Language=409")
    if not english.Count:
        raise SystemExit("Install an English Windows voice, or use --mock")
    voice.Voice = english.Item(0)
    stream.Format.Type = 39  # SAFT48kHz16BitStereo
    voice.AudioOutputStream = stream
    voice.Speak(text)
    return np.frombuffer(bytes(stream.GetData()), dtype=np.int16).astype(np.float32) / 32768


def make_painter() -> Callable[[str], None] | None:
    if sys.platform != "win32":
        return None
    from PyQt6.QtWidgets import QApplication

    from subglass.config.schema import OverlayConfig, UiConfig
    from subglass.ui.overlay_window import OverlayWindow

    app = QApplication.instance() or QApplication([])
    window = OverlayWindow(UiConfig(), OverlayConfig())

    def paint(text: str) -> None:
        now = now_ms()
        line = RenderedUtterance("u", 1, text, text, [], True, now, now + 7000)
        window.show_payload(OverlayRenderPayload([line], "listening", "click_through", 0.0))
        window.grab()

    paint.app = app  # type: ignore[attr-defined]  # Qt dies when its application is collected
    return paint


def peak_memory() -> dict[str, float]:
    info = psutil.Process().memory_info()
    peak = {"peak_rss_mb": getattr(info, "peak_wset", info.rss) / 2**20}
    try:
        import pynvml

        pynvml.nvmlInit()
        used = pynvml.nvmlDeviceGetMemoryInfo(pynvml.nvmlDeviceGetHandleByIndex(0)).used
        peak["gpu_memory_used_mb"] = used / 2**20
    except Exception:  # no NVIDIA driver or no pynvml: the column is simply left out
        pass
    return peak


def run(profile: str, iterations: int, mock: bool) -> dict[str, Any]:
    config = SubGlassConfig()
    if mock:
        vad: Any = EnergyVad()
        asr: Any = ScriptedAsr()
        translator: Any = PhraseBook()
    else:
        store = ModelsStore()
        gpu, cpu = asr_model_ids(config, "gpu" if profile == "gpu" else "cpu")
        vad = OnnxSileroVad(store.ensure(SILERO) / "silero_vad_v5.onnx")
        asr = FasterWhisperProvider(lambda: store.ensure(cpu), store.ensure(gpu) if gpu else None)
        model_id = mt_model_id("en", "uk")
        assert model_id is not None
        translator = CTranslate2Translator(store.ensure(model_id), 4 if profile == "gpu" else 2)
    glossary = LocalJsonGlossaryRepository([asset_path("assets/glossaries/en_it_core.json")])
    service = GlossaryTranslationService(glossary, translator, "uk")
    paint = make_painter()
    asr.warmup()
    service.translate(asr.transcribe(_segment(np.zeros(16_000, np.float32))))
    if paint:
        paint("warm up")

    report: dict[str, Any] = {
        "profile": profile,
        "mock": mock,
        "iterations": iterations,
        "asr_model": asr.model_id,
        "asr_degraded": bool(getattr(asr, "degraded", False)),
        "mt_model": translator.provider_id,
        "cpu": platform.processor(),
        "clips": {},
    }
    for name, sentence in CLIPS.items():
        audio = tone(2.0 if name.startswith("short") else 8.0) if mock else speak(sentence)
        report["clips"][name] = _measure(audio, iterations, vad, asr, service, paint)
    report["memory"] = {key: round(value) for key, value in peak_memory().items()}
    return report


def _segment(pcm: Pcm) -> SpeechSegment:
    return SpeechSegment("s", "u", 1, 0, now_ms(), pcm, False, "vad_silence")


def _measure(
    audio: Pcm,
    iterations: int,
    vad: Any,
    asr: Any,
    service: GlossaryTranslationService,
    paint: Callable[[str], None] | None,
) -> dict[str, Any]:
    metrics = MetricsRegistry(window=1_000_000)

    def timed[T](stage: str, call: Callable[..., T], *args: Any) -> tuple[T, float]:
        started = time.perf_counter()
        result = call(*args)
        elapsed = (time.perf_counter() - started) * 1000
        metrics.record(stage, elapsed)
        return result, elapsed

    block = RATE * 32 // 1000 * CHANNELS
    for _ in range(iterations):
        resampler, frames = StreamingResampler(RATE, CHANNELS), []
        for start in range(0, len(audio) - block + 1, block):
            frames += timed("resample", resampler.process, audio[start : start + block])[0]
        vad.reset_state()
        for frame in frames:
            timed("vad", vad.score, frame)
        transcript, asr_ms = timed("asr", asr.transcribe, _segment(np.concatenate(frames)))
        translation, mt_ms = timed("glossary_mt", service.translate, transcript)
        paint_ms = timed("ui_paint", paint, translation.translated_text)[1] if paint else 0.0
        metrics.record("compute", asr_ms + mt_ms + paint_ms)
        metrics.record("perceived", asr_ms + mt_ms + paint_ms + HANGOVER_MS)
    return {
        "audio_s": round(len(audio) / RATE / CHANNELS, 1),
        "stages": {
            stage: {"p50_ms": round(values["p50"], 2), "p95_ms": round(values["p95"], 2)}
            for stage, values in metrics.snapshot().items()
        },
    }


def to_markdown(report: dict[str, Any]) -> str:
    clips = report["clips"]
    stages = list(next(iter(clips.values()))["stages"])
    header = " | ".join(f"{name} ({clip['audio_s']} s)" for name, clip in clips.items())
    rows = [
        f"| `{stage}` | "
        + " | ".join(
            f"{clip['stages'][stage]['p50_ms']:.1f} / {clip['stages'][stage]['p95_ms']:.1f}"
            for clip in clips.values()
        )
        + " |"
        for stage in stages
    ]
    memory = ", ".join(f"{key} {value}" for key, value in report["memory"].items())
    return "\n".join(
        [
            f"Profile `{report['profile']}`{' (mock models)' if report['mock'] else ''}, "
            f"{report['asr_model']} + {report['mt_model']}, {report['iterations']} iterations. "
            f"{memory}.",
            "",
            f"| Stage, p50 / p95 ms | {header} |",
            "| :--- |" + " ---: |" * len(clips),
            *rows,
        ]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", choices=["gpu", "cpu"], default="cpu")
    parser.add_argument("--iterations", type=int, default=50)
    parser.add_argument("--mock", action="store_true", help="measure everything but the models")
    parser.add_argument("--json", type=Path, help="also write the full report here")
    args = parser.parse_args()
    report = run(args.profile, max(1, args.iterations), args.mock)
    if args.json:
        args.json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    else:
        print(json.dumps(report, indent=2))
    print(to_markdown(report))


if __name__ == "__main__":
    main()

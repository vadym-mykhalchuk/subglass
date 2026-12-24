from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest

from subglass.asr.base import ASRProvider
from subglass.asr.faster_whisper import FasterWhisperProvider, without_padding
from subglass.config.models_store import asr_model_ids
from subglass.config.schema import SubGlassConfig
from subglass.contracts.models import PipelineHealthEvent, SpeechSegment

CPU, GPU = Path("faster-whisper-small.en"), Path("faster-whisper-large-v3-turbo")


class FakeLoader:
    def __init__(self, fail_on: str = "") -> None:
        self.fail_on = fail_on  # "load", "run" or nothing
        self.loads: list[tuple[str, dict[str, Any]]] = []
        self.runs: list[dict[str, Any]] = []

    def __call__(self, path: str, **options: Any) -> FakeLoader:
        self.loads.append((path, options))
        self.device = options["device"]
        if self.fail_on == "load" and self.device == "cuda":
            raise RuntimeError("Library cublas64_12.dll is not found or cannot be loaded")
        return self

    def transcribe(self, _audio: object, **options: Any) -> tuple[Iterator[Any], None]:
        self.runs.append(options)
        return self._segments(self.device), None

    def _segments(self, device: str) -> Iterator[Any]:
        if self.fail_on == "run" and device == "cuda":
            raise RuntimeError("CUDA failed with error out of memory")
        word = SimpleNamespace(word=" closure", start=0.5, end=0.9, probability=0.8)
        common = {"avg_logprob": -0.2, "no_speech_prob": 0.1, "words": [word]}
        yield SimpleNamespace(text=" A closure", compression_ratio=1.0, **common)
        yield SimpleNamespace(text=" works.", compression_ratio=1.5, **(common | {"words": None}))


def speech(partial: bool = False) -> SpeechSegment:
    reason = "interim_cadence" if partial else "vad_silence"
    return SpeechSegment("s", "u", 3, 1000, 2000, np.zeros(16000, np.float32), partial, reason)


def provider(loader: FakeLoader, gpu: Path | None, **options: Any) -> FasterWhisperProvider:
    return FasterWhisperProvider(lambda: CPU, gpu, load_model=loader, **options)


def test_transcript_fields() -> None:
    asr = provider(FakeLoader(), None)
    assert isinstance(asr, ASRProvider)
    result = asr.transcribe(speech())
    assert result.text == "A closure works."
    assert (result.utterance_id, result.revision, result.segment_end_ms) == ("u", 3, 2000)
    assert [(w.start_ms, w.end_ms) for w in result.words] == [(1500, 1900)]
    assert result.compression_ratio == 1.5
    assert result.is_final and result.asr_latency_ms >= 0


def test_gpu_options() -> None:
    loader = FakeLoader()
    asr = provider(loader, GPU)
    asr.warmup()
    asr.transcribe(speech(partial=True), "prompt")
    asr.transcribe(speech())
    assert loader.loads == [(str(GPU), {"device": "cuda", "compute_type": "int8_float16"})]
    assert [run["beam_size"] for run in loader.runs] == [1, 1, 5]
    assert loader.runs[1]["initial_prompt"] == "prompt"
    assert all(r["word_timestamps"] and not r["vad_filter"] for r in loader.runs)
    assert not asr.degraded


@pytest.mark.parametrize(("lang", "model"), [("en", "small.en"), ("uk", "small"), ("pl", "small")])
def test_cpu_model_follows_the_source_language(lang: str, model: str) -> None:
    config = SubGlassConfig()
    config.translation.source_lang = lang
    assert asr_model_ids(config, "cpu") == (None, f"faster-whisper-{model}")
    loader = FakeLoader()
    asr = provider(loader, None, source_lang=lang)
    asr.transcribe(speech())
    (_, options), *_ = loader.loads
    assert options["compute_type"] == "int8" and 1 <= options["cpu_threads"] <= 4
    assert loader.runs[0]["language"] == lang


@pytest.mark.parametrize("fail_on", ["load", "run"])
def test_gpu_failure_falls_back_to_cpu_once(
    fail_on: str, health: list[PipelineHealthEvent]
) -> None:
    loader = FakeLoader(fail_on)
    asr = provider(loader, GPU, health_callback=health.append)
    assert asr.transcribe(speech()).text == "A closure works."
    assert asr.transcribe(speech()).text == "A closure works."
    assert [options["device"] for _, options in loader.loads] == ["cuda", "cpu"]
    assert asr.degraded and asr.model_id == CPU.name and asr.device == "cpu"
    assert [e.code for e in health] == ["VRAM_PRESSURE_DEGRADE"]


def test_gpu_failure_during_warmup_falls_back_to_cpu(health: list[PipelineHealthEvent]) -> None:
    asr = provider(FakeLoader("run"), GPU, health_callback=health.append)
    asr.warmup()
    assert asr.degraded and asr.device == "cpu"
    assert [e.code for e in health] == ["VRAM_PRESSURE_DEGRADE"]


@pytest.mark.parametrize(("retry_logprob", "text"), [(-0.3, "whole sentence"), (-2.0, "The")])
def test_collapsed_sentence_is_retried_without_the_prompt(retry_logprob: float, text: str) -> None:
    def part(content: str, logprob: float) -> SimpleNamespace:
        return SimpleNamespace(
            text=content, words=None, avg_logprob=logprob, no_speech_prob=0.1, compression_ratio=1.0
        )

    loader = FakeLoader()
    asr = provider(loader, None)
    prompts: list[str] = []
    full: list[bool] = []

    def decode(
        _audio: object, _beam: int, prompt: str, *, partial: bool = False
    ) -> list[SimpleNamespace]:
        prompts.append(prompt)
        full.append(getattr(loader, "full_window", False))
        return [part("The", -2.2)] if prompt else [part("whole sentence", retry_logprob)]

    asr._decode = decode  # type: ignore[method-assign]
    assert asr.transcribe(speech(), "hint").text == text
    assert asr.transcribe(speech(partial=True), "hint").text == "The"
    assert prompts == ["hint", "", "hint"]
    assert full == [False, True, False]


@pytest.mark.parametrize(("spoken", "kept"), [(0, 1000), (300, 1000), (1000, 1400), (2900, 3000)])
def test_window_is_as_long_as_the_phrase(spoken: int, kept: int) -> None:
    features = np.zeros((80, 3000), np.float32)
    features[:, :spoken] = 0.5
    assert without_padding(features).shape == (80, kept)


def test_cpu_errors_are_not_swallowed() -> None:
    loader = FakeLoader()
    asr = provider(loader, None)
    loader.transcribe = lambda *_a, **_k: (_ for _ in ()).throw(RuntimeError("bad"))  # type: ignore
    with pytest.raises(RuntimeError, match="bad"):
        asr.transcribe(speech())


def test_cpu_skips_alignment_for_drafts_only() -> None:
    loader = FakeLoader()
    asr = provider(loader, None)
    asr.warmup()
    asr.transcribe(speech(partial=True))
    asr.transcribe(speech())
    assert [r["word_timestamps"] for r in loader.runs] == [True, False, True]


def test_alignment_follows_device_after_fallback() -> None:
    loader = FakeLoader("run")
    asr = provider(loader, GPU)
    asr.transcribe(speech(partial=True))
    asr.transcribe(speech())
    assert [r["word_timestamps"] for r in loader.runs] == [True, False, True]


def test_language_follows_the_speech() -> None:
    loader = FakeLoader()
    asr = provider(loader, None, source_lang="auto")

    def hear(partial: bool = False, **heard: float) -> str:
        loader.heard = heard
        loader.runs.clear()
        return asr.transcribe(speech(partial), "prompt").source_lang

    assert hear(en=0.9) == "en" and len(loader.runs) == 1
    assert hear(ru=0.7, en=0.2) == "en"  # not sure enough
    assert hear(de=0.9, en=0.05) == "en"  # not one of the three
    assert hear(partial=True, ru=0.95) == "ru"
    # Decoded once more in the right language, without the text in the old one.
    assert [run["language"] for run in loader.runs] == ["en", "ru"]
    assert [run["initial_prompt"] for run in loader.runs] == ["prompt", None]
    assert hear(partial=True, uk=0.9) == "ru"  # the start of a phrase sounds the same in both
    assert hear(uk=0.9) == "uk"

    fixed = provider(loader, None, source_lang="ru")
    loader.heard = {"en": 1.0}
    assert fixed.transcribe(speech()).source_lang == "ru"

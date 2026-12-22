"""Regressions found during the CPU and first-run audit."""

from pathlib import Path

import httpx
import pytest

from subglass.config.loader import asset_path
from subglass.config.models_store import ModelMissingError, ModelsStore
from subglass.config.schema import VadConfig
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.glossary.matcher import GlossaryMatcher
from subglass.mt.ctranslate2_local import repair_numbers
from subglass.vad.chunker import VadChunker
from tests.conftest import ScriptedVad
from tests.unit.test_models_store import CONTENT, MANIFEST


@pytest.mark.parametrize("mode", ["range", "ignored", "stale", "rejected", "complete"])
def test_resumed_download(data_dir: Path, mode: str) -> None:
    part = data_dir / "models/m/model.bin.part"
    part.parent.mkdir(parents=True)
    part.write_bytes(
        CONTENT if mode == "complete" else b"x" * 100 if mode == "stale" else CONTENT[:100]
    )
    requested = []

    def handler(request):
        header = request.headers.get("range")
        requested.append(header)
        if header:
            assert header == "bytes=100-"
            if mode == "rejected":
                return httpx.Response(416)
            if mode != "ignored":
                span = f"bytes 100-{len(CONTENT) - 1}/{len(CONTENT)}"
                return httpx.Response(206, content=CONTENT[100:], headers={"Content-Range": span})
        return httpx.Response(200, content=CONTENT)

    store = ModelsStore(False, MANIFEST, httpx.MockTransport(handler))
    assert store.missing_bytes(["m"]) == len(CONTENT) - part.stat().st_size
    result = store.ensure("m")
    assert (result / "model.bin").read_bytes() == CONTENT
    assert store.missing_bytes(["m"]) == 0 and not part.exists()
    assert len(requested) == (
        0 if mode == "complete" else 2 if mode in {"rejected", "stale"} else 1
    )


def test_invalid_range_never_installed(data_dir: Path) -> None:
    store = ModelsStore(
        False, MANIFEST, httpx.MockTransport(lambda r: httpx.Response(206, content=CONTENT))
    )
    with pytest.raises(ModelMissingError):
        store.ensure("m")
    assert not (data_dir / "models/m/model.bin").exists()


@pytest.mark.parametrize(
    ("phrase", "expected"),
    [
        ("In Kubernetes, the pod is running.", ["Kubernetes", "pod"]),
        ("A pod of dolphins.", []),
        ("We need 8 GB and 2 GiB.", ["GB", "GiB"]),
        ("The unit is 12 Gb, not 12 GB.", ["GB"]),
        ("A python swallowed a mouse.", []),
        ("A cup of java.", []),
        ("The pipeline carries water.", []),
        ("We use Prime and Probe.", ["Prime and Probe"]),
        ("A Python script.", ["Python"]),
        ("He recovered from TB.", []),
    ],
)
def test_pack(phrase, expected):
    pack = LocalJsonGlossaryRepository([asset_path("assets/glossaries/en_it_core.json")])
    _, matches = GlossaryMatcher(pack.entries()).protect(phrase, "exact", "nmt_token")
    assert [m.canonical_term for m in matches] == expected


def test_benchmark_counts_actual_output():
    from benchmarks.messy_speech import score

    pack = LocalJsonGlossaryRepository([asset_path("assets/glossaries/en_it_core.json")])
    matcher = GlossaryMatcher(pack.entries())
    ref = "The cache is empty."
    wrong = score([{"source": ref, "translated": "Помилка.", "asr_ms": 1}], ref, matcher)
    assert wrong["terms"] == "0/1" and wrong["source_terms"] == "1/1"
    assert score([], ref, matcher)["word_error_rate"] == 1.0


def test_fraction_and_sentence_boundary():
    assert repair_numbers("Clock 3.5 GHz", "Тактова частота 3. 5 GHz") == "Тактова частота 3.5 GHz"
    assert repair_numbers("Page 1. 2 more.", "Сторінка 1. 2 далі.") == "Сторінка 1. 2 далі."


def test_busy_worker_only_slows_drafts():
    chunker = VadChunker(VadConfig(), ScriptedVad())
    chunker.adjust_cadence(5000)
    assert chunker._cadence == 38
    chunker.adjust_cadence(12)
    assert chunker._cadence == 16
    disabled = VadChunker(VadConfig(partial_cadence_ms=0), ScriptedVad())
    disabled.adjust_cadence(5000)
    assert disabled._cadence == 0

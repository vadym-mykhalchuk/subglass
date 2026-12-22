"""How subtitles hold up on real people: accents, fillers, noise, half-finished sentences.

    uv run python benchmarks/messy_speech.py talks/ --start talk-a=480 --seconds 150

`talks/` holds pairs of a recording and its human-checked subtitles: `talk-a.opus`, `talk-a.srt`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from itertools import pairwise
from pathlib import Path
from typing import Any

import av
import numpy as np

from subglass.app import DOMAIN_HINT
from subglass.asr.faster_whisper import FasterWhisperProvider
from subglass.asr.stabilizer import AsrStabilizer
from subglass.config.loader import asset_path
from subglass.config.models_store import OPUS_EN_UK, SILERO, ModelsStore
from subglass.config.schema import VadConfig
from subglass.contracts.models import FRAME_MS, AudioFrame
from subglass.glossary.loader import LocalJsonGlossaryRepository
from subglass.glossary.matcher import GlossaryMatcher
from subglass.mt.ctranslate2_local import CTranslate2Translator
from subglass.mt.service import GlossaryTranslationService
from subglass.vad.chunker import VadChunker
from subglass.vad.silero import OnnxSileroVad

RATE = 16_000
FRAME = RATE * FRAME_MS // 1000
_CUE = re.compile(r"(\d+):(\d+):(\d+)[,.](\d+) --> .*\n([\s\S]*?)(?:\n\s*\n|\Z)")
_DRIFT_S = 30
_RUSSIAN = re.compile(r"[ыэёъ]|\b(?:как|если|только|хорошо|что|потому|потом|оно|много)\b", re.I)
_FILLER = {"um", "uh", "uhm", "er", "erm", "ah", "hmm", "mm"}


def read_excerpt(path: Path, start: float, seconds: float) -> np.ndarray:
    chunks: list[np.ndarray] = []
    with av.open(str(path)) as media:
        media.seek(int(start * av.time_base))
        resampler = av.AudioResampler("s16", "mono", RATE)
        for frame in media.decode(audio=0):
            if frame.time is None or frame.time < start:
                continue
            if frame.time >= start + seconds:
                break
            chunks += [part.to_ndarray()[0] for part in resampler.resample(frame)]
    return np.concatenate(chunks).astype(np.float32) / 32768


def spoken_words(text: str) -> list[str]:
    words = re.findall(r"[\w'+#]+", text.lower().replace("’", "'"))
    return [w for w in words if w not in _FILLER]


def reference(path: Path, start: float, seconds: float) -> str:
    cues = _CUE.findall(path.read_text(encoding="utf-8-sig").replace("\r", ""))
    texts = [
        text
        for h, m, s, ms, text in cues
        if start <= int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000 < start + seconds
    ]
    return " ".join(re.sub(r"<[^>]+>|\{[^}]+\}", "", " ".join(texts)).split())


def align(expected: list[str], heard: list[str]) -> tuple[int, int, int]:
    """Fewest word errors, and the slice of `expected` that was spoken in the excerpt.

    Subtitle timing drifts by many seconds, so words before and after the excerpt cost nothing.
    """
    row = [(j, 0) for j in range(len(heard) + 1)]  # errors, where the match starts
    best = (*row[-1], 0)
    for i, word in enumerate(expected, 1):
        previous, row = row, [(0, i)]
        for j, other in enumerate(heard, 1):
            row.append(
                min(
                    (previous[j][0] + 1, previous[j][1]),
                    (row[j - 1][0] + 1, row[j - 1][1]),
                    (previous[j - 1][0] + (word != other), previous[j - 1][1]),
                )
            )
        best = min(best, (*row[-1], i))
    return best


def subtitle(audio: np.ndarray, models: dict[str, Any]) -> list[dict[str, Any]]:
    translate = GlossaryTranslationService(models["glossary"], models["mt"], "uk").translate
    chunker = VadChunker(VadConfig(partial_cadence_ms=0), models["vad"])
    stabilizer = AsrStabilizer(DOMAIN_HINT)
    segments = [
        segment
        for i in range(len(audio) // FRAME)
        for segment in chunker.push(
            AudioFrame(i, i * FRAME_MS, audio[i * FRAME : (i + 1) * FRAME], "file")
        )
    ]
    lines = []
    for segment in segments + chunker.flush():
        raw = models["asr"].transcribe(segment, stabilizer.initial_prompt)
        clean = stabilizer.process(segment, raw)
        line = translate(clean) if clean else None
        lines.append(
            {
                "at_s": round(segment.start_ms / 1000, 1),
                "asr_ms": round(raw.asr_latency_ms),
                "logprob": round(raw.avg_logprob, 2),
                "raw": raw.text,
                "source": line.source_text if line else "",
                "translated": line.translated_text if line else "",
            }
        )
    return lines


def score(lines: list[dict[str, Any]], nearby: str, matcher: GlossaryMatcher) -> dict[str, Any]:
    """Compare subtitles with the human ones that were on screen around the excerpt."""
    shown = [line for line in lines if line["source"]]
    sources = [spoken_words(line["source"]) for line in shown]
    heard, expected = [word for source in sources for word in source], spoken_words(nearby)
    errors, start, end = align(expected, heard)

    def terms(words: list[str]) -> Counter[str]:
        matches = matcher.protect(" ".join(words), "exact", "nmt_token")[1]
        return Counter(m.canonical_term for m in matches)

    wanted, got = terms(expected[start:end]), terms(heard)
    return {
        "word_error_rate": round(errors / max(end - start, 1), 3),
        "terms": f"{(wanted & got).total()}/{wanted.total()}",
        "missed_terms": dict(wanted - got),
        "extra_terms": dict(got - wanted),
        "lines": len(shown),
        "lines_up_to_2_words": sum(len(s) <= 2 for s in sources),
        "repeated_lines": sum(a == b for a, b in pairwise(sources)),
        "russian_lines": sum(bool(_RUSSIAN.search(line["translated"])) for line in shown),
        "asr_ms_p50": round(float(np.median([line["asr_ms"] for line in lines]))),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--only", nargs="*", default=[], help="file names without the extension")
    parser.add_argument("--start", nargs="*", default=[], metavar="NAME=SECONDS")
    parser.add_argument("--seconds", type=float, default=150)
    parser.add_argument("--json", type=Path, help="also save every line here")
    args = parser.parse_args()
    starts = {name: float(at) for name, at in (item.split("=") for item in args.start)}
    store = ModelsStore(offline=True)
    models = {
        "vad": OnnxSileroVad(store.ensure(SILERO) / "silero_vad_v5.onnx"),
        "asr": FasterWhisperProvider(lambda: store.ensure("faster-whisper-small.en")),
        "mt": CTranslate2Translator(store.ensure(OPUS_EN_UK)),
        "glossary": LocalJsonGlossaryRepository([asset_path("assets/glossaries/en_it_core.json")]),
    }
    report = {}
    for subtitles in sorted(args.folder.glob("*.srt")):
        name = subtitles.stem
        recording = next((p for p in args.folder.glob(f"{name}.*") if p != subtitles), None)
        if recording is None or (args.only and name not in args.only):
            continue
        start = starts.get(name, 0.0)
        audio = read_excerpt(recording, start, args.seconds)
        models["vad"].reset_state()
        lines = subtitle(audio, models)
        nearby = reference(subtitles, start - _DRIFT_S, args.seconds + 2 * _DRIFT_S)
        summary = score(lines, nearby, GlossaryMatcher(models["glossary"].entries()))
        print(json.dumps({name: summary}, ensure_ascii=False), flush=True)
        report[name] = {**summary, "transcript": lines}
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    main()

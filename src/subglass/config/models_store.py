"""Pinned model downloads with SHA-256 verification under `<data dir>/models`."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import httpx

from subglass.config.loader import asset_path, data_dir
from subglass.config.schema import SPOKEN, SubGlassConfig

Profile = Literal["gpu", "cpu"]
Progress = Callable[[str, int, int], None]

SILERO = "silero-vad-v5"
OPUS_EN_UK = "opus-mt-en-uk-ct2-int8"
QUICKMT_EN_RU = "quickmt-en-ru-ct2"
NLLB = "nllb-200-distilled-600M-ct2-int8"
PARAKEET = "parakeet-tdt-0.6b-v3-uk-int8"
_CHUNK = 1 << 20


class ModelMissingError(RuntimeError):
    def __init__(self, model_id: str, directory: Path) -> None:
        super().__init__(
            f"Model {model_id} is missing or damaged in {directory}. "
            "Connect to the internet and run: subglass models prefetch"
        )
        self.model_id = model_id


def whisper_model_id(name: str) -> str:
    return f"faster-whisper-{name}"


def offers_parakeet(config: SubGlassConfig, profile: Profile) -> bool:
    """It mixes Ukrainian words into Russian speech, and an NVIDIA card runs Whisper fast enough."""
    return profile == "cpu" and config.translation.source_lang in ("en", "uk")


def asr_model_ids(config: SubGlassConfig, profile: Profile) -> tuple[str | None, str]:
    """`(gpu model or None, cpu model)` for the configured source language."""
    english = config.translation.source_lang == "en"
    cpu = config.asr.cpu_model_en if english else config.asr.cpu_model_multilingual
    if cpu == PARAKEET:
        if offers_parakeet(config, profile):
            return None, PARAKEET
        cpu = "small.en" if english else "small"
    gpu = whisper_model_id(config.asr.gpu_model) if profile == "gpu" else None
    return gpu, whisper_model_id(cpu)


def mt_model_id(source_lang: str, target_lang: str) -> str | None:
    """The local translation model for a language pair, or None when nothing is translated."""
    if source_lang == target_lang:
        return None
    # On real conference speech these are 5 to 6 times faster than NLLB and read no worse.
    small = {("en", "uk"): OPUS_EN_UK, ("en", "ru"): QUICKMT_EN_RU}
    return small.get((source_lang, target_lang), NLLB)


def choose_model(config: SubGlassConfig, name: str, profile: Profile) -> None:
    """`name` is multilingual. Two of them also have a version that knows only English."""
    if profile == "gpu":
        config.asr.gpu_model = name
        return
    config.asr.cpu_model_multilingual = name
    config.asr.cpu_model_en = f"{name}.en" if name in ("base", "small") else name


def chosen_model(config: SubGlassConfig, profile: Profile) -> str:
    """The model in use, named as `choose_model` takes it."""
    gpu, cpu = asr_model_ids(config, profile)
    return (gpu or cpu).removeprefix(whisper_model_id("")).removesuffix(".en")


def translation_model(config: SubGlassConfig, spoken: str, target_lang: str) -> str | None:
    """The local model that this session needs for speech in `spoken`, if any."""
    translation = config.translation
    only_cards = spoken in ("ru", "uk") and not translation.translate_uk_ru
    if translation.mt_provider == "identity" or only_cards:
        return None
    return mt_model_id(spoken, target_lang)


def required_models(config: SubGlassConfig, profile: Profile) -> list[str]:
    """Everything a session can need offline, including the CPU model used after a GPU failure."""
    source, target = config.translation.source_lang, config.translation.target_lang
    local = [
        translation_model(config, s, target) for s in (SPOKEN if source == "auto" else [source])
    ]
    models = (SILERO, *asr_model_ids(config, profile), *local)
    return list(dict.fromkeys(model for model in models if model))


class ModelsStore:
    def __init__(
        self,
        offline: bool = False,
        manifest: dict[str, Any] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self.root = data_dir() / "models"
        self._offline = offline
        self._transport = transport
        self._models: dict[str, Any] = (
            manifest
            or json.loads(asset_path("assets/models_manifest.json").read_text(encoding="utf-8"))
        )["models"]

    def ensure(self, model_id: str, progress: Progress = lambda *_: None) -> Path:
        """Return the verified model directory, downloading what is missing unless offline."""
        if model_id not in self._models:
            raise ValueError(f"Unknown model {model_id!r}; known: {', '.join(self._models)}")
        directory = self.root / model_id
        for name, spec in self._models[model_id]["files"].items():
            path = directory / name
            if self._is_verified(path, spec):
                continue
            if self._offline:
                raise ModelMissingError(model_id, directory)
            try:
                self._download(model_id, path, spec, progress)
            except (httpx.HTTPError, OSError, ValueError) as error:
                raise ModelMissingError(model_id, directory) from error
        return directory

    @staticmethod
    def _stamp(path: Path) -> Path:
        return path.with_name(f"{path.name}.sha256")

    def _is_verified(self, path: Path, spec: dict[str, Any]) -> bool:
        """Hash a file once, then trust it while its size and mtime stay the same."""
        if not path.exists() or path.stat().st_size != spec["size"]:
            return False
        expected = f"{spec['sha256']} {path.stat().st_mtime_ns}"
        stamp = self._stamp(path)
        try:
            if stamp.read_text(encoding="ascii") == expected:
                return True
        except OSError, UnicodeError:
            pass
        with path.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != spec["sha256"]:
                return False
        stamp.write_text(expected, encoding="ascii")
        return True

    def _download(
        self, model_id: str, path: Path, spec: dict[str, Any], progress: Progress
    ) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{path.name}.part")
        size = int(spec["size"])
        label = f"{model_id}/{path.name}"
        with httpx.Client(follow_redirects=True, timeout=30, transport=self._transport) as client:
            for attempt in range(3):
                offset = part.stat().st_size if part.exists() else 0
                if offset > size:
                    part.unlink()
                    offset = 0
                progress(label, offset, size)
                try:
                    if offset < size:
                        headers = {"Accept-Encoding": "identity"}
                        if offset:
                            headers["Range"] = f"bytes={offset}-"
                        with client.stream("GET", spec["url"], headers=headers) as response:
                            if offset and response.status_code == 416:
                                part.unlink()
                                continue
                            response.raise_for_status()
                            if response.status_code == 206:
                                span = f"bytes {offset}-{size - 1}/{size}"
                                if response.headers.get("Content-Range") != span:
                                    raise ValueError("Unexpected download range")
                            else:
                                offset = 0
                            free = shutil.disk_usage(path.parent).free
                            old_size = part.stat().st_size if part.exists() else 0
                            if free + old_size < size:
                                raise OSError(28, "Not enough disk space")
                            done = offset
                            with part.open("ab" if offset else "wb") as target:
                                for chunk in response.iter_bytes(_CHUNK):
                                    done += len(chunk)
                                    if done > size:
                                        raise ValueError("Unexpected file size")
                                    target.write(chunk)
                                    progress(label, done, size)
                except httpx.TransportError:
                    if attempt == 2:
                        raise
                    time.sleep(0.5 * 2**attempt)
                    continue
                with part.open("rb") as handle:
                    digest = hashlib.file_digest(handle, "sha256").hexdigest()
                if part.stat().st_size == size and digest == spec["sha256"]:
                    os.replace(part, path)
                    self._stamp(path).write_text(
                        f"{digest} {path.stat().st_mtime_ns}", encoding="ascii"
                    )
                    return
                part.unlink()
                if not offset:
                    break
        raise ValueError(f"Size or checksum mismatch for {path.name}")

    def missing_bytes(self, ids: list[str]) -> int:
        """Fast estimate for the setup screen. ensure() verifies files before use."""
        total = 0
        for model in ids:
            for name, spec in self._models[model]["files"].items():
                path = self.root / model / name
                if path.is_file() and path.stat().st_size == spec["size"]:
                    continue
                part = path.with_name(f"{name}.part")
                total += max(0, spec["size"] - (part.stat().st_size if part.is_file() else 0))
        return total

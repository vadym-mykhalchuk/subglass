"""Pinned model downloads with SHA-256 verification under `<data dir>/models`."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

import httpx

from subglass.config.loader import asset_path, data_dir
from subglass.config.schema import SubGlassConfig

Profile = Literal["gpu", "cpu"]
Progress = Callable[[str, int, int], None]

SILERO = "silero-vad-v5"
OPUS_EN_UK = "opus-mt-en-uk-ct2-int8"
NLLB = "nllb-200-distilled-600M-ct2-int8"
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


def asr_model_ids(config: SubGlassConfig, profile: Profile) -> tuple[str | None, str]:
    """`(gpu model or None, cpu model)` for the configured source language."""
    english = config.translation.source_lang == "en"
    cpu = config.asr.cpu_model_en if english else config.asr.cpu_model_multilingual
    gpu = whisper_model_id(config.asr.gpu_model) if profile == "gpu" else None
    return gpu, whisper_model_id(cpu)


def mt_model_id(source_lang: str, target_lang: str) -> str | None:
    """The local translation model for a language pair, or None when nothing is translated."""
    if source_lang == target_lang:
        return None
    # On real conference speech opus-mt was both more fluent and 5x faster than NLLB (see README).
    return OPUS_EN_UK if (source_lang, target_lang) == ("en", "uk") else NLLB


def required_models(config: SubGlassConfig, profile: Profile) -> list[str]:
    """Everything a session can need offline, including the CPU model used after a GPU failure."""
    gpu, cpu = asr_model_ids(config, profile)
    translation = config.translation
    local_mt = (
        None
        if translation.mt_provider == "identity"
        else mt_model_id(translation.source_lang, translation.target_lang)
    )
    return [model for model in (SILERO, gpu, cpu, local_mt) if model]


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
        if stamp.exists() and stamp.read_text(encoding="ascii") == expected:
            return True
        with path.open("rb") as handle:
            if hashlib.file_digest(handle, "sha256").hexdigest() != spec["sha256"]:
                return False
        stamp.write_text(expected, encoding="ascii")
        return True

    def _download(
        self, model_id: str, path: Path, spec: dict[str, Any], progress: Progress
    ) -> None:
        # shortcut: an interrupted download starts over; add HTTP Range if that ever hurts.
        path.parent.mkdir(parents=True, exist_ok=True)
        part = path.with_name(f"{path.name}.part")
        digest = hashlib.sha256()
        done = 0
        with (
            httpx.Client(follow_redirects=True, timeout=30, transport=self._transport) as client,
            client.stream("GET", spec["url"]) as response,
            part.open("wb") as handle,
        ):
            response.raise_for_status()
            for chunk in response.iter_bytes(_CHUNK):
                handle.write(chunk)
                digest.update(chunk)
                done += len(chunk)
                progress(f"{model_id}/{path.name}", done, spec["size"])
        if digest.hexdigest() != spec["sha256"]:
            part.unlink()
            raise ValueError(f"Checksum mismatch for {path.name}")
        os.replace(part, path)
        self._stamp(path).write_text(
            f"{spec['sha256']} {path.stat().st_mtime_ns}", encoding="ascii"
        )

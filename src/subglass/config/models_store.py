"""Pinned model downloads with SHA-256 verification under `<data dir>/models`."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from subglass.config.loader import asset_path, data_dir
from subglass.config.schema import SPOKEN, SubGlassConfig

if TYPE_CHECKING:
    import httpx

Profile = Literal["gpu", "cpu"]
Progress = Callable[[str, int, int], None]

SILERO = "silero-vad-v5"
OPUS_EN_UK = "opus-mt-en-uk-ct2-int8"
QUICKMT_EN_RU = "quickmt-en-ru-ct2"
NLLB = "nllb-200-distilled-600M-ct2-int8"
PARAKEET = "parakeet-tdt-0.6b-v3-uk-int8"
PARAKEET_EN = "parakeet-unified-en-0.6b-int8"  # stands in for it when the speech is English


class ModelMissingError(RuntimeError):
    """A model is not on this computer and cannot be downloaded now."""

    def __init__(self, model_id: str, directory: Path) -> None:
        super().__init__(
            f"Model {model_id} is missing or damaged in {directory}. "
            "Connect to the internet and run: subglass models prefetch"
        )
        self.model_id = model_id


def whisper_model_id(name: str) -> str:
    """The name of a Whisper model in the manifest."""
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
            return None, PARAKEET_EN if english else PARAKEET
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
    if cpu == PARAKEET_EN:
        return PARAKEET
    return (gpu or cpu).removeprefix(whisper_model_id("")).removesuffix(".en")


def translation_model(config: SubGlassConfig, spoken: str, target_lang: str) -> str | None:
    """The local model that this session needs for speech in `spoken`, if any."""
    translation = config.translation
    only_cards = spoken in ("ru", "uk") and not translation.translate_uk_ru
    if translation.mt_provider == "identity" or only_cards:
        return None
    return mt_model_id(spoken, target_lang)


def heard_languages(config: SubGlassConfig) -> tuple[str, ...]:
    """The languages that may be spoken: three with automatic detection, otherwise one."""
    source = config.translation.source_lang
    return SPOKEN if source == "auto" else (source,)


def translation_models(config: SubGlassConfig) -> list[str]:
    """The local translation models for every language that this session may hear."""
    target = config.translation.target_lang
    models = (translation_model(config, spoken, target) for spoken in heard_languages(config))
    return [model for model in models if model]


def required_models(config: SubGlassConfig, profile: Profile) -> list[str]:
    """Everything a session can need offline, including the CPU model used after a GPU failure."""
    models = (SILERO, *asr_model_ids(config, profile), *translation_models(config))
    return list(dict.fromkeys(model for model in models if model))


class ModelsStore:
    """The folder with the models. The manifest pins the address, size and SHA-256 of every file."""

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
            self._download(model_id, path, spec, progress)
        return directory

    @staticmethod
    def _stamp(path: Path) -> Path:
        """The small file next to a model file that says: this one has been checked."""
        return path.with_name(f"{path.name}.sha256")

    @staticmethod
    def _seal(path: Path, spec: dict[str, Any]) -> str:
        """What the stamp has to contain. A changed file no longer matches it."""
        return f"{spec['sha256']} {path.stat().st_mtime_ns}"

    def _is_verified(self, path: Path, spec: dict[str, Any]) -> bool:
        """Hash a file once, then trust it while its size and mtime stay the same."""
        if not path.exists() or path.stat().st_size != spec["size"]:
            return False
        expected = self._seal(path, spec)
        stamp = self._stamp(path)
        try:
            # Hashing gigabytes at every start would take longer than loading them.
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
        """Fetch one file. Any failure becomes the one error that the panel can explain."""
        from subglass.config.download import FAILURES, download

        size, label = int(spec["size"]), f"{model_id}/{path.name}"
        try:
            download(
                spec["url"],
                size,
                spec["sha256"],
                path,
                lambda done: progress(label, done, size),
                self._transport,
            )
            self._stamp(path).write_text(self._seal(path, spec), encoding="ascii")
        except FAILURES as error:
            raise ModelMissingError(model_id, self.root / model_id) from error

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

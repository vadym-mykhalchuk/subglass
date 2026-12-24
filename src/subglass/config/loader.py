"""Atomic `config.toml` storage and corrupt-file recovery."""

from __future__ import annotations

import os
import time
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import tomli_w
from pydantic import ValidationError

from subglass.config.schema import SubGlassConfig
from subglass.contracts.models import HealthCallback, PipelineHealthEvent, ignore_health


def data_dir() -> Path:
    """`%LOCALAPPDATA%\\SubGlass`, or `SUBGLASS_CONFIG_DIR` when set."""
    if override := os.environ.get("SUBGLASS_CONFIG_DIR"):
        return Path(override)
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "SubGlass"


def config_path() -> Path:
    return data_dir() / "config.toml"


def asset_path(relative: str) -> Path:
    """Find a bundled file in the installed package or the repo checkout."""
    package = Path(__file__).resolve().parents[1]
    for root in (package, package.parents[1]):
        if (root / relative).exists():
            return root / relative
    raise FileNotFoundError(relative)


def save_config(config: SubGlassConfig) -> None:
    """Write a new file and swap it in, so that a crash never leaves half of the settings."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    # The process number keeps two copies of SubGlass from writing the same file.
    tmp = path.with_name(f"{path.name}.tmp.{os.getpid()}")
    with tmp.open("wb") as handle:
        tomli_w.dump(config.model_dump(mode="json"), handle)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)


def load_config(health_callback: HealthCallback = ignore_health) -> SubGlassConfig:
    """Read the settings. A broken file is set aside, not deleted, and the defaults take over."""
    path = config_path()
    if not path.exists():
        config = SubGlassConfig()
        save_config(config)
        return config
    try:
        return SubGlassConfig.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError, ValidationError) as error:
        quarantine = path.with_name(f"{path.name}.corrupt.{int(time.time())}")
        os.replace(path, quarantine)
        config = SubGlassConfig()
        save_config(config)
        health_callback(
            PipelineHealthEvent(
                component="config",
                severity="warning",
                code="CONFIG_QUARANTINED",
                message=f"Invalid config moved to {quarantine.name}; defaults restored",
                metrics={"error": type(error).__name__},
            )
        )
        return config


@contextmanager
def saved_settings() -> Iterator[SubGlassConfig]:
    """Change the file, not the session config, which may hold command line overrides."""
    saved = load_config()
    yield saved
    save_config(saved)

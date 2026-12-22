import tomllib
from pathlib import Path

import pytest
from pydantic import ValidationError

from subglass.config.loader import asset_path, config_path, load_config, save_config
from subglass.config.schema import SubGlassConfig, VadConfig

SECTIONS = {
    "general",
    "runtime",
    "observability",
    "audio",
    "vad",
    "asr",
    "translation",
    "glossary",
    "ui",
    "overlay",
}


def test_first_load_writes_defaults_with_all_sections(data_dir: Path) -> None:
    config = load_config()
    written = tomllib.loads(config_path().read_text(encoding="utf-8"))
    assert set(written) == SECTIONS | {"schema_version"}
    assert written["vad"]["min_speech_ms"] == 352
    assert written["translation"]["target_lang"] == "uk"
    assert load_config() == config
    assert [p.name for p in data_dir.iterdir()] == ["config.toml"]  # no temp file left


def test_round_trip_keeps_edits() -> None:
    config = SubGlassConfig()
    config.ui.font_size_pt = 22
    config.glossary.packs.append("C:/packs/мій.json")
    save_config(config)
    assert load_config() == config


@pytest.mark.parametrize(
    "broken",
    [
        "schema_version = ",
        "schema_version = 2",
        'schema_version = 1\ntarget_lang = "uk"',
        "[vad]\npreroll_ms = 300",
        "[ui]\nopacity = 7",
    ],
)
def test_bad_config_is_quarantined(broken: str, data_dir: Path, health: list) -> None:
    data_dir.mkdir()
    config_path().write_text(broken, encoding="utf-8")
    assert load_config(health.append) == SubGlassConfig()
    kept = list(data_dir.glob("config.toml.corrupt.*"))
    assert [p.read_text(encoding="utf-8") for p in kept] == [broken]
    assert [e.code for e in health] == ["CONFIG_QUARANTINED"]
    assert load_config(health.append) == SubGlassConfig()
    assert len(health) == 1


def test_vad_rules() -> None:
    with pytest.raises(ValidationError):
        VadConfig(onset_prob=0.3, offset_prob=0.5)
    with pytest.raises(ValidationError):
        VadConfig(hard_max_ms=704)
    assert VadConfig(partial_cadence_ms=0).partial_cadence_ms == 0


def test_missing_asset() -> None:
    with pytest.raises(FileNotFoundError):
        asset_path("assets/nope.json")

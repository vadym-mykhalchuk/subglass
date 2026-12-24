from dataclasses import replace
from pathlib import Path

import pytest

from subglass.config.models_store import ModelMissingError
from subglass.ui.panel_text import PanelState, describe

READY = PanelState(
    ui_language="en",
    source_lang="en",
    target_lang="uk",
    status="listening",
    begun=True,
    running=True,
    pending=False,
    error=None,
    notice="",
    estimate_mb=0,
    offline=False,
    cloud=False,
    hidden=False,
    interactive=False,
    hotkey_pause="Win+Alt+P",
    hotkey_hide="",
)


def missing(cause: Exception | None) -> ModelMissingError:
    error = ModelMissingError("m", Path("models"))
    error.__cause__ = cause
    return error


@pytest.mark.parametrize(
    ("change", "phase", "words"),
    [
        ({}, "ready", "blue word"),
        ({"cloud": True}, "ready", "cloud translation"),
        ({"interactive": True}, "ready", "lower right corner"),
        ({"hidden": True}, "ready", "press the tray menu"),  # no hotkey was free
        ({"status": "paused", "hidden": True}, "paused", "Win+Alt+P"),
        ({"status": "reconnecting"}, "reconnecting", "output device"),
        ({"status": "degraded"}, "degraded", "fallback"),
        ({"begun": False, "running": False, "estimate_mb": 812}, "setup", "about 812 MB"),
        ({"begun": False, "running": False, "source_lang": "de"}, "setup", "in DE. "),
        ({"running": False, "notice": "Loading models…"}, "loading", "Checking files"),
        ({"pending": True}, "loading", "Checking files"),
        ({"error": MemoryError(), "running": False}, "retry", "free up memory"),
        ({"error": missing(OSError(28, "full"))}, "retry", "disk space and retry"),
        ({"error": missing(None), "offline": True}, "retry", "offline mode"),
        ({"error": missing(OSError(5, "x"))}, "retry", "connection"),
        ({"error": RuntimeError()}, "retry", "logs folder"),
    ],
)
def test_every_state_has_its_words(change: dict[str, object], phase: str, words: str) -> None:
    state = replace(READY, **change)  # type: ignore[arg-type]
    text = describe(state)
    assert text.phase == phase and words in text.info and text.progress is None
    for language in ("uk", "ru"):
        other = describe(replace(state, ui_language=language))
        assert other.phase == phase
        assert not {other.title, other.info, other.action} & {text.title, text.info, text.action}


@pytest.mark.parametrize(
    ("file", "task"),
    [
        ("faster-whisper-small.en/model.bin", "Speech recognition"),
        ("silero-vad-v5/silero.onnx", "Voice detection"),
        ("opus-mt-en-uk-ct2-int8/model.bin", "Translation"),
    ],
)
def test_a_download_shows_what_and_how_much(file: str, task: str) -> None:
    text = describe(replace(READY, running=False, notice=f"Downloading {file}: 37%"))
    assert text.info == f"{task} · {file.split('/')[1]} · 37%" and text.progress == 37

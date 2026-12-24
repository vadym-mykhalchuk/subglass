import subprocess
import sys

import pytest

from subglass import __version__
from subglass.cli import main


def test_version() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "subglass", "--version"], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == f"subglass {__version__}" == "subglass 0.4.1"


def test_help_lists_commands(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--help"])
    assert stop.value.code == 0
    assert "models" in capsys.readouterr().out


def test_unknown_profile_is_rejected() -> None:
    with pytest.raises(SystemExit) as stop:
        main(["models", "prefetch", "--profile", "tpu"])
    assert stop.value.code == 2

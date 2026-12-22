import os
import subprocess
import sys
from pathlib import Path

import pytest

from subglass import __version__, cli
from subglass.cli import main


def test_version() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "subglass", "--version"], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == f"subglass {__version__}" == "subglass 0.2.1"


def test_help_lists_commands(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stop:
        main(["--help"])
    assert stop.value.code == 0
    assert "models" in capsys.readouterr().out


def test_unknown_profile_is_rejected() -> None:
    with pytest.raises(SystemExit) as stop:
        main(["models", "prefetch", "--profile", "tpu"])
    assert stop.value.code == 2


@pytest.mark.skipif(sys.platform != "win32", reason="needs a Windows console")
def test_overlay_leaves_a_console_of_its_own() -> None:
    script = (
        "import ctypes, sys; from subglass import cli; cli._leave_own_console()\n"
        "print('still works', flush=True)\n"
        "sys.exit(ctypes.windll.kernel32.GetConsoleProcessList((ctypes.c_ulong * 1)(), 1))"
    )
    hidden = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW)
    # The python.exe of a venv is a launcher, which would be a second program in the console.
    python = sys._base_executable
    source = str(Path(cli.__file__).parents[1])
    result = subprocess.run(
        [python, "-c", script],
        creationflags=subprocess.CREATE_NEW_CONSOLE,
        startupinfo=hidden,
        env={**os.environ, "PYTHONPATH": source},
        timeout=30,
    )
    assert result.returncode == 0  # no console left, and printing did not fail

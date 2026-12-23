"""Command line entry point."""

from __future__ import annotations

import argparse
import ctypes
import os
import sys
from pathlib import Path

from subglass import __version__


def _add_dll_directories() -> None:
    """Let CTranslate2 find the CUDA libraries in the bundle or in the nvidia-* wheels."""
    if sys.platform != "win32":
        return
    if getattr(sys, "frozen", False):
        bundle = Path(sys.executable).parent
        directories = [bundle, bundle / "_internal"]
    else:
        directories = list(Path(sys.prefix, "Lib", "site-packages", "nvidia").glob("*/bin"))
    for directory in filter(Path.is_dir, directories):
        os.add_dll_directory(str(directory))
        # CTranslate2 loads cuBLAS by bare name, a lookup that only honours PATH.
        os.environ["PATH"] = f"{directory}{os.pathsep}{os.environ['PATH']}"


def _leave_own_console() -> None:
    """Close the terminal window that Windows opens for a shortcut or a double click."""
    if sys.platform != "win32" or not (sys.stdout and sys.stdout.isatty()):
        return
    kernel32 = ctypes.WinDLL("kernel32")
    if kernel32.GetConsoleProcessList((ctypes.c_ulong * 1)(), 1) != 1:
        return  # the user typed the command in a terminal of their own
    # Without a console every print would fail, so the output goes nowhere from here on.
    nowhere = os.open(os.devnull, os.O_RDWR)
    for stream in range(3):
        os.dup2(nowhere, stream)
    sys.stdout = sys.stderr = os.fdopen(nowhere, "w")
    kernel32.FreeConsole()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="subglass", description="Live subtitle overlay")
    parser.add_argument("--version", action="version", version=f"subglass {__version__}")
    commands = parser.add_subparsers(dest="command")

    run = commands.add_parser("run", help="start the overlay (default)")
    run.add_argument("--profile", choices=["auto", "gpu", "cpu"])
    run.add_argument(
        "--source-lang", metavar="LANG", help="like en, or auto for English, Russian and Ukrainian"
    )
    run.add_argument("--target-lang", metavar="LANG")
    run.add_argument("--offline", action="store_true", help="never touch the network")

    doctor = commands.add_parser("doctor", help="check the desktop bundle without capturing audio")
    doctor.add_argument(
        "--models", action="store_true", help="also test cached English to Ukrainian models"
    )

    models = commands.add_parser("models", help="manage local models")
    actions = models.add_subparsers(dest="action", required=True)
    prefetch = actions.add_parser("prefetch", help="download and verify models for offline use")
    prefetch.add_argument("--profile", choices=["gpu", "cpu"], required=True)
    return parser


def _prefetch(profile: str) -> int:
    from subglass.config.loader import load_config
    from subglass.config.models_store import ModelMissingError, ModelsStore, required_models

    last = ""

    def show(name: str, done: int, total: int) -> None:
        nonlocal last
        line = f"{name}: {done * 100 // total}%"
        if line != last:
            print(f"\r{line:<70}", end="" if done < total else "\n", flush=True)
            last = line

    store = ModelsStore()
    try:
        for model_id in required_models(load_config(), "gpu" if profile == "gpu" else "cpu"):
            print(f"ok  {store.ensure(model_id, show)}")
    except ModelMissingError as error:
        print(f"\n{error}\nCause: {error.__cause__}", file=sys.stderr)
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    _add_dll_directories()
    args = _parser().parse_args(argv)
    if args.command == "doctor":
        from subglass.doctor import check

        return check(args.models)
    if args.command == "models":
        return _prefetch(args.profile)

    _leave_own_console()  # before the slow imports, so that the window is gone sooner
    from subglass.app import run

    return run(
        profile=getattr(args, "profile", None),
        source_lang=getattr(args, "source_lang", None),
        target_lang=getattr(args, "target_lang", None),
        offline=getattr(args, "offline", False),
    )


if __name__ == "__main__":
    sys.exit(main())

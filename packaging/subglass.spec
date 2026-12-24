# Build with: SUBGLASS_BUILD_VARIANT=cpu|cuda12 uv run pyinstaller packaging/subglass.spec --noconfirm
import os
import shutil
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

VARIANT = os.environ.get("SUBGLASS_BUILD_VARIANT", "cpu")
if VARIANT not in {"cpu", "cuda12"}:
    raise SystemExit(f"SUBGLASS_BUILD_VARIANT must be cpu or cuda12, not {VARIANT!r}")

ROOT = Path(SPECPATH).parent
NVIDIA = Path(sys.prefix, "Lib", "site-packages", "nvidia")

cuda_binaries = []
if VARIANT == "cuda12":
    for package in ("cublas", "cudnn"):
        dlls = sorted((NVIDIA / package / "bin").glob("*.dll"))
        if not dlls:
            raise SystemExit(f"nvidia/{package} is missing; run: uv sync --extra dev --extra cuda")
        cuda_binaries += [(str(dll), ".") for dll in dlls]

analysis = Analysis(
    [str(ROOT / "src" / "subglass" / "__main__.py")],
    pathex=[str(ROOT / "src")],
    binaries=cuda_binaries,
    datas=[
        (str(ROOT / "assets"), "subglass/assets"),
        (str(ROOT / "LICENSE"), "."),
        *collect_data_files("faster_whisper"),
        *copy_metadata("keyring"),  # keyring finds its backends through entry points
    ],
    # All are imported by name at runtime, so the analysis cannot see them.
    hiddenimports=[
        "comtypes",
        "comtypes.client",
        "keyring.backends.Windows",
        "runpy",
        "subglass.__main__",
    ],
    excludes=["tkinter", "torch", "transformers", "pytest", "mypy", "PIL"],
    noarchive=True,
)


def is_cuda(name):
    # The ctranslate2 wheel ships a small cuDNN stub even for CPU users.
    return Path(name).name.lower().startswith(("cublas", "cudnn", "cufft", "nvblas"))


if VARIANT == "cpu":
    analysis.binaries = [entry for entry in analysis.binaries if not is_cuda(entry[0])]
# The analysis finds the CUDA libraries a second time in their packages; 1.8 GB is enough once.
analysis.binaries = [e for e in analysis.binaries if not e[0].replace("\\", "/").startswith("nvidia/")]

# Python's own signed programs start SubGlass: antiviruses distrust unsigned launchers built for it.
# shortcut: Task Manager therefore calls it "Python"; ship our own signed SubGlass.exe once the
# project has a signature, for example the free one from SignPath Foundation (signpath.org).
bundle = Path(DISTPATH, "subglass")
internal = bundle / "_internal"
shutil.rmtree(bundle, ignore_errors=True)
programs = [(name, Path(sys.base_prefix, name), "") for name in ("python.exe", "pythonw.exe")]
for name, source, _ in [*analysis.binaries, *analysis.datas, *programs]:
    target = internal / name
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
# This file limits Python to its own folder, whatever else is installed on the computer.
(internal / "python{}{}._pth".format(*sys.version_info)).write_text(".\n", encoding="utf-8")
shutil.copyfile(ROOT / "packaging" / "SubGlass.cmd", bundle / "SubGlass.cmd")

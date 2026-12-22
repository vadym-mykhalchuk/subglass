# Build with: SUBGLASS_BUILD_VARIANT=cpu|cuda12 uv run pyinstaller packaging/subglass.spec --noconfirm
import os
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
    [str(ROOT / "packaging" / "launcher.py")],
    pathex=[str(ROOT / "src")],
    binaries=cuda_binaries,
    datas=[
        (str(ROOT / "assets"), "assets"),
        (str(ROOT / "LICENSE"), "."),
        *collect_data_files("faster_whisper"),
        *copy_metadata("keyring"),  # keyring finds its backends through entry points
    ],
    # Both are imported by name at runtime, so the analysis cannot see them.
    hiddenimports=["comtypes", "comtypes.client", "keyring.backends.Windows"],
    excludes=["tkinter", "torch", "transformers", "pytest", "mypy", "PIL"],
)


def is_cuda(name):
    # The ctranslate2 wheel ships a small cuDNN stub even for CPU users.
    return Path(name).name.lower().startswith(("cublas", "cudnn", "cufft", "nvblas"))


if VARIANT == "cpu":
    analysis.binaries = [entry for entry in analysis.binaries if not is_cuda(entry[0])]
# The analysis finds the CUDA libraries a second time in their packages; 1.8 GB is enough once.
analysis.binaries = [e for e in analysis.binaries if not e[0].replace("\\", "/").startswith("nvidia/")]


def version_file(program):
    # A file name that differs from OriginalFilename looks like a disguised program to antiviruses.
    text = (ROOT / "packaging" / "version_info.txt").read_text(encoding="utf-8")
    target = Path(workpath) / f"{program}-version.txt"
    target.write_text(text.replace("subglass.exe", f"{program}.exe"), encoding="utf-8")
    return str(target)


pyz = PYZ(analysis.pure)
exe = EXE(
    pyz,
    analysis.scripts,
    exclude_binaries=True,
    name="subglass",
    icon=str(ROOT / "assets" / "icons" / "subglass_tray.ico"),
    version=version_file("subglass"),
    # A console program so that `--version` and `models prefetch` can print; when started from
    # Explorer the console is hidden right away. Windows Terminal ignores that, so `run` also
    # leaves the console.
    console=True,
    hide_console="hide-early",
)
desktop = EXE(
    pyz,
    analysis.scripts,
    exclude_binaries=True,
    name="SubGlassDesktop",
    icon=str(ROOT / "assets" / "icons" / "subglass_tray.ico"),
    version=version_file("SubGlassDesktop"),
    console=False,
)
COLLECT(desktop, exe, analysis.binaries, analysis.datas, name="subglass")

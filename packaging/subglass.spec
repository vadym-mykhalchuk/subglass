# Build with: SUBGLASS_BUILD_VARIANT=cpu|cuda12 uv run pyinstaller packaging/subglass.spec --noconfirm
import os
import shutil
import sys
from pathlib import Path
from zipfile import ZipFile, ZipInfo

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
    # The second line is only for anyio's test plugin and the command line of httpx.
    excludes=["tkinter", "torch", "transformers", "mypy", "PIL"]
    + ["pytest", "_pytest", "pygments", "setuptools"],
    noarchive=True,
)


def is_cuda(name):
    # The ctranslate2 wheel ships a small cuDNN stub even for CPU users.
    return Path(name).name.lower().startswith(("cublas", "cudnn", "cufft", "nvblas"))


if VARIANT == "cpu":
    analysis.binaries = [entry for entry in analysis.binaries if not is_cuda(entry[0])]
# The analysis finds the CUDA libraries a second time in their packages; 1.8 GB is enough once.
# Windows 10 and 11 always use their own C runtime, even if a program brings a copy.
analysis.binaries = [
    entry
    for entry in analysis.binaries
    if not entry[0].replace("\\", "/").startswith(("nvidia/", "api-ms-win-", "ucrtbase."))
]

# Python's own signed programs start SubGlass: antiviruses distrust unsigned launchers built for it.
# shortcut: Task Manager therefore calls it "Python"; ship our own signed SubGlass.exe once the
# project has a signature, for example the free one from SignPath Foundation (signpath.org).
bundle = Path(DISTPATH, "subglass")
internal = bundle / "_internal"
shutil.rmtree(bundle, ignore_errors=True)
programs = [(name, Path(sys.base_prefix, name), "") for name in ("python.exe", "pythonw.exe")]
python = "python{}{}".format(*sys.version_info)
internal.mkdir(parents=True)
# The layout of python.org's embeddable package: the standard library is one zip. Its files carry
# no dates, so the zip is the same in every version.
with ZipFile(internal / f"{python}.zip", "w") as library:
    for name, source, _ in sorted([*analysis.binaries, *analysis.datas, *programs]):
        if name.endswith(".pyc") and Path(name).parts[0].split(".")[0] in sys.stdlib_module_names:
            library.writestr(ZipInfo(name), Path(source).read_bytes())
            continue
        target = internal / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
# This file limits Python to its own folder, whatever else is installed on the computer.
(internal / f"{python}._pth").write_text(f"{python}.zip\n.\n", encoding="utf-8")
shutil.copyfile(ROOT / "packaging" / "SubGlass.cmd", bundle / "SubGlass.cmd")

"""Build the current user's Windows installer from the CPU PyInstaller folder."""

from __future__ import annotations

import argparse
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", default="makensis")
    args = parser.parse_args()
    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"][
        "version"
    ]
    bundle = ROOT / "dist" / "subglass"
    # The uninstaller removes exactly these.
    if {p.name for p in bundle.glob("*")} != {"SubGlassDesktop.exe", "subglass.exe", "_internal"}:
        raise SystemExit("Run pyinstaller packaging/subglass.spec first")
    subprocess.run(
        [
            args.compiler,
            "/INPUTCHARSET",
            "UTF8",
            f"/DVERSION={version}",
            str(ROOT / "packaging" / "installer.nsi"),
        ],
        check=True,
    )


if __name__ == "__main__":
    main()

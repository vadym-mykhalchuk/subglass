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
    if not (bundle / "SubGlassDesktop.exe").is_file():
        raise SystemExit("Run pyinstaller packaging/subglass.spec first")
    # Only delete files from this bundle. User content and model cache are separate.
    lines = []
    for path in sorted(bundle.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        name = str(path.relative_to(bundle)).replace("$", "$$")
        op = "RMDir" if path.is_dir() else "Delete"
        lines.append(f'{op} "$INSTDIR\\{name}"')
    include = ROOT / "build" / "installed-files.nsh"
    include.parent.mkdir(exist_ok=True)
    include.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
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

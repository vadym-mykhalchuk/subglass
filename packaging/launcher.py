"""PyInstaller entry point: it needs a script, not a package."""

import sys

from subglass.cli import main

sys.exit(main())

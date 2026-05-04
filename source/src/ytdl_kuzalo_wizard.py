"""PyInstaller entry-point shim for the wizard exe.

Lives OUTSIDE the package so PyInstaller preserves package context for
ytdl_kuzalo.wizard's relative imports.
"""

import sys

from ytdl_kuzalo.wizard import main


if __name__ == "__main__":
    sys.exit(main())

"""PyInstaller entry-point shim for the daemon exe.

Lives OUTSIDE the package so PyInstaller preserves package context
for relative imports inside ytdl_kuzalo.server_entry.
"""

import sys

from ytdl_kuzalo.server_entry import main


if __name__ == "__main__":
    sys.exit(main())

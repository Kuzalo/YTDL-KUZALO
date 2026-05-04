"""PyInstaller entry-point shim for the CLI exe.

Lives OUTSIDE the package so PyInstaller treats it as a top-level script
(otherwise relative imports inside ytdl_kuzalo break — see PyInstaller
issue #2560 and friends).
"""

from ytdl_kuzalo.main import main


if __name__ == "__main__":
    main()

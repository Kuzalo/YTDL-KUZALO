"""Entrypoint module. Wired to the `ytdl-kuzalo` and `ytdlk` console scripts."""

from __future__ import annotations

import sys


def _force_utf8_io() -> None:
    """Avoid Windows charmap (cp1252) crashes when stdout is not a TTY (pipes, files, CI)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


_force_utf8_io()


# Make bundled ffmpeg/ffprobe/deno (if present in <app_dir>/bin/) visible to
# yt-dlp's subprocess calls. No-op in source mode without bundled bins.
from ._paths import prepend_bundled_bin_to_path  # noqa: E402

prepend_bundled_bin_to_path()


def _write_crash_log(exc: BaseException) -> None:
    """Last-ditch error logger. Vital under pythonw.exe / a frozen no-console
    bundle: silent autostart crashes leave a trace at ~/.ytdl-kuzalo/crash.log."""
    import traceback
    from datetime import datetime
    from pathlib import Path
    from ._paths import crash_log_dir
    try:
        err_dir = crash_log_dir()
        err_dir.mkdir(parents=True, exist_ok=True)
        err_file = err_dir / "crash.log"
        with err_file.open("a", encoding="utf-8") as f:
            f.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S} ---\n")
            f.write(f"argv: {sys.argv!r}\n")
            f.write(f"cwd:  {Path.cwd()}\n")
            traceback.print_exception(type(exc), exc, exc.__traceback__, file=f)
    except Exception:  # noqa: BLE001
        # If even the crash log fails, there's nothing more we can do.
        pass


from .cli import app  # noqa: E402  (import after stdio reconfig is intentional)


def main() -> None:
    try:
        app()
    except SystemExit:
        raise  # Typer/Click use SystemExit for normal flow; never log.
    except BaseException as e:
        _write_crash_log(e)
        raise


if __name__ == "__main__":
    main()

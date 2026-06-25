"""Frozen-mode entry point for the daemon.

This is the script PyInstaller wraps as `ytdl-kuzalo-server.exe`.
The Inno Setup installer registers it under Task Scheduler ONLOGON.

Why a separate entry point (instead of reusing cli.py's `serve` command):
  - Faster boot (no Typer/Rich dispatcher)
  - No console output paths under console=False
  - Reads optional <app_dir>/config.py for OUTPUT_DIR / PORT overrides
"""

from __future__ import annotations

import sys


def _force_utf8_io() -> None:
    """Avoid Windows charmap (cp1252) crashes when stdout is not a TTY."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


_force_utf8_io()


def _load_user_overrides() -> tuple:
    """Read <app_dir>/config.py if present. Returns (output_root | None, port | None).

    Robust to a partially-written or corrupt config.py — never crash here.
    The user wants the server to come up on bad config; defaults take over.
    """
    from pathlib import Path

    from ._paths import app_dir

    cfg = app_dir() / "config.py"
    if not cfg.exists():
        return (None, None)

    sys.path.insert(0, str(cfg.parent))
    try:
        import importlib

        # Force re-read in case this entry point gets imported twice in a session.
        if "config" in sys.modules:
            del sys.modules["config"]
        user_cfg = importlib.import_module("config")
    except Exception:
        return (None, None)

    output_root = None
    port = None
    raw_out = getattr(user_cfg, "OUTPUT_DIR", None)
    if raw_out:
        try:
            output_root = Path(str(raw_out)).expanduser()
        except (TypeError, ValueError):
            pass
    raw_port = getattr(user_cfg, "PORT", None)
    if raw_port is not None:
        try:
            port = int(raw_port)
        except (TypeError, ValueError):
            pass
    return (output_root, port)


def _configure_for_frozen() -> tuple:
    """Set PATH for bundled tools, resolve config, init DEFAULT_CONFIG."""
    from pathlib import Path

    from . import config as config_mod
    from ._paths import prepend_bundled_bin_to_path

    prepend_bundled_bin_to_path()

    output_root_override, port_override = _load_user_overrides()
    output_root = output_root_override or (Path.home() / "Downloads")
    port = port_override or 7531

    output_root.mkdir(parents=True, exist_ok=True)
    config_mod.DEFAULT_CONFIG = config_mod.Config(output_root=output_root)
    return (port, output_root)


def _write_crash_log(exc: BaseException) -> None:
    """Mirror main.py: dump tracebacks to ~/.ytdl-kuzalo/crash.log."""
    import traceback
    from datetime import datetime
    from pathlib import Path

    from ._paths import crash_log_dir

    try:
        err_dir = crash_log_dir()
        err_dir.mkdir(parents=True, exist_ok=True)
        with (err_dir / "crash.log").open("a", encoding="utf-8") as f:
            f.write(f"\n--- {datetime.now():%Y-%m-%d %H:%M:%S} (server_entry) ---\n")
            f.write(f"argv: {sys.argv!r}\n")
            f.write(f"cwd:  {Path.cwd()}\n")
            traceback.print_exception(type(exc), exc, exc.__traceback__, file=f)
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    try:
        # Load a runtime-updated yt-dlp (if one was staged) BEFORE anything
        # imports yt_dlp. promote_staged() applies a pending update here, while
        # active/ is not yet import-locked; activate() puts it on sys.path so it
        # shadows the stale copy frozen into the bundle.
        from . import updater
        try:
            updater.promote_staged()
            updater.activate()
        except Exception:  # noqa: BLE001
            pass  # any failure -> fall back to the frozen yt-dlp (the floor)

        port, _output = _configure_for_frozen()
        from .cli import _setup_logging
        _setup_logging()
        from .server import run_server
        run_server(host="127.0.0.1", port=port)
        return 0
    except KeyboardInterrupt:
        return 0
    except BaseException as e:  # noqa: BLE001
        _write_crash_log(e)
        return 1


if __name__ == "__main__":
    sys.exit(main())

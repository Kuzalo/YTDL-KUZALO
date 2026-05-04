"""Frozen-aware path resolution.

In source mode, runtime files (logs, config) live next to the package.
In a PyInstaller --onedir bundle, sys.executable is the .exe and we want
runtime files next to it (e.g. %LOCALAPPDATA%\\YTDL-Kuzalo\\), NOT in
_internal/ where __file__ points.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_dir() -> Path:
    """Folder for user-editable config, logs, sibling exes.

    Frozen : directory containing the .exe.
    Source : project root (parent of src/).
    """
    if is_frozen():
        return Path(sys.executable).resolve().parent
    # __file__ → src/ytdl_kuzalo/_paths.py → up 3 = project root
    return Path(__file__).resolve().parents[2]


def bundled_bin_dir() -> Path | None:
    """Directory holding bundled ffmpeg.exe / ffprobe.exe / deno.exe, if any.

    The Inno Setup installer drops these in <app_dir>/bin/. In source mode
    they may also live there (during dev), or be on PATH already.

    Returns None if the directory does not exist.
    """
    candidate = app_dir() / "bin"
    return candidate if candidate.is_dir() else None


def prepend_bundled_bin_to_path() -> None:
    """Prepend <app_dir>/bin/ to PATH so subprocesses (yt-dlp) find bundled tools.

    Idempotent. Safe to call from any entry point.
    """
    bin_dir = bundled_bin_dir()
    if bin_dir is None:
        return
    bin_str = str(bin_dir)
    current = os.environ.get("PATH", "")
    parts = current.split(os.pathsep)
    if bin_str in parts:
        return
    os.environ["PATH"] = bin_str + os.pathsep + current


def crash_log_dir() -> Path:
    """User-writable place for crash dumps. Always under HOME (never inside %PROGRAMFILES%)."""
    return Path.home() / ".ytdl-kuzalo"

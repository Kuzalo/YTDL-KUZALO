"""Static configuration for ytdl-kuzalo."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ._paths import app_dir


@dataclass(frozen=True)
class Config:
    """Default paths and runtime preferences."""

    output_root: Path = field(default_factory=lambda: Path.home() / "Downloads")
    log_dir: Path = field(default_factory=lambda: app_dir() / "logs")
    default_container: str = "mp4"
    default_audio_format: str = "m4a"
    min_ytdlp_version: str = "2025.11.12"


DEFAULT_CONFIG = Config()

"""yt-dlp format selector builders."""

from __future__ import annotations

QUALITY_HEIGHTS: dict[str, int | None] = {
    "best": None,
    "4k": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
}

AUDIO_FORMATS: set[str] = {"mp3", "m4a", "opus"}


def quality_to_height_filter(quality: str) -> str:
    """Translate a friendly quality label to a yt-dlp height filter, e.g. '1080p' -> '[height<=1080]'."""
    q = quality.lower()
    if q not in QUALITY_HEIGHTS:
        valid = ", ".join(QUALITY_HEIGHTS)
        raise ValueError(f"Unknown quality '{quality}'. Choose from: {valid}.")
    height = QUALITY_HEIGHTS[q]
    return f"[height<={height}]" if height else ""


def build_video_only_selector(quality: str = "best") -> str:
    """Best video-only stream (no audio), respecting the quality cap."""
    h = quality_to_height_filter(quality)
    return f"bv*{h}/b{h}"


def build_audio_selector(audio_format: str = "m4a") -> str:
    """Best audio stream, biased to a container that allows lossless remux when possible."""
    fmt = audio_format.lower()
    if fmt not in AUDIO_FORMATS:
        valid = ", ".join(sorted(AUDIO_FORMATS))
        raise ValueError(f"Unknown audio format '{audio_format}'. Choose from: {valid}.")
    if fmt == "m4a":
        return "ba[ext=m4a]/ba"
    if fmt == "opus":
        return "ba[ext=webm]/ba"
    return "ba"


def build_full_selector(quality: str = "best") -> str:
    """Best video + best audio, merged. Falls back to best combined stream if separation fails."""
    h = quality_to_height_filter(quality)
    return f"bv*{h}+ba/b{h}"

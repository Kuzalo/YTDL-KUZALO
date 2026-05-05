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

VIDEO_CODECS: set[str] = {"original", "h264"}
AUDIO_FORMATS: set[str] = {"original", "m4a", "opus", "mp3"}


def quality_to_height_filter(quality: str) -> str:
    """Translate a friendly quality label to a yt-dlp height filter, e.g. '1080p' -> '[height<=1080]'."""
    q = quality.lower()
    if q not in QUALITY_HEIGHTS:
        valid = ", ".join(QUALITY_HEIGHTS)
        raise ValueError(f"Unknown quality '{quality}'. Choose from: {valid}.")
    height = QUALITY_HEIGHTS[q]
    return f"[height<={height}]" if height else ""


def _validate_codec(codec: str) -> str:
    c = codec.lower()
    if c not in VIDEO_CODECS:
        valid = ", ".join(sorted(VIDEO_CODECS))
        raise ValueError(f"Unknown codec '{codec}'. Choose from: {valid}.")
    return c


def build_video_only_selector(quality: str = "best", codec: str = "original") -> str:
    """Best video-only stream (no audio). codec='h264' restricts to AVC1 in mp4."""
    h = quality_to_height_filter(quality)
    c = _validate_codec(codec)
    if c == "h264":
        return f"bv*[vcodec^=avc1]{h}/b[ext=mp4]{h}"
    return f"bv*{h}/b{h}"


def build_audio_selector(audio_format: str = "original") -> str:
    """Best audio stream. 'original'/'mp3' = raw ba (post-processor re-encodes mp3),
    'm4a'/'opus' = container-biased remux."""
    fmt = audio_format.lower()
    if fmt not in AUDIO_FORMATS:
        valid = ", ".join(sorted(AUDIO_FORMATS))
        raise ValueError(f"Unknown audio format '{audio_format}'. Choose from: {valid}.")
    if fmt == "m4a":
        return "ba[ext=m4a]/ba"
    if fmt == "opus":
        return "ba[ext=webm]/ba"
    # "original" and "mp3"
    return "ba"


def build_full_selector(quality: str = "best", codec: str = "original") -> str:
    """Best video + best audio merged. codec='h264' restricts video to AVC1 and audio to AAC, output mp4."""
    h = quality_to_height_filter(quality)
    c = _validate_codec(codec)
    if c == "h264":
        return f"bv*[vcodec^=avc1]{h}+ba[acodec^=mp4a]/b[ext=mp4]{h}"
    return f"bv*{h}+ba/b{h}"

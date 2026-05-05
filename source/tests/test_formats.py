"""Unit tests for src/ytdl_kuzalo/formats.py."""

from __future__ import annotations

import pytest

from ytdl_kuzalo.formats import (
    AUDIO_FORMATS,
    VIDEO_CODECS,
    build_audio_selector,
    build_full_selector,
    build_video_only_selector,
)


# ---------- video selectors ----------

class TestFullSelector:
    def test_default_is_original_best(self):
        assert build_full_selector() == "bv*+ba/b"

    def test_original_with_quality_cap(self):
        assert build_full_selector("1080p", "original") == "bv*[height<=1080]+ba/b[height<=1080]"

    def test_h264_best(self):
        sel = build_full_selector("best", "h264")
        assert sel == "bv*[vcodec^=avc1]+ba[acodec^=mp4a]/b[ext=mp4]"

    def test_h264_with_quality(self):
        sel = build_full_selector("720p", "h264")
        assert sel == "bv*[vcodec^=avc1][height<=720]+ba[acodec^=mp4a]/b[ext=mp4][height<=720]"

    def test_unknown_codec_raises(self):
        with pytest.raises(ValueError, match="codec"):
            build_full_selector("best", "vp42")


class TestVideoOnlySelector:
    def test_default_original(self):
        assert build_video_only_selector() == "bv*/b"

    def test_h264(self):
        assert build_video_only_selector("best", "h264") == "bv*[vcodec^=avc1]/b[ext=mp4]"

    def test_h264_with_cap(self):
        assert build_video_only_selector("1080p", "h264") == "bv*[vcodec^=avc1][height<=1080]/b[ext=mp4][height<=1080]"


class TestVideoCodecsSet:
    def test_set_contains_expected(self):
        assert VIDEO_CODECS == {"original", "h264"}


# ---------- audio selector ----------

class TestAudioSelector:
    def test_default_is_original(self):
        assert build_audio_selector() == "ba"

    def test_original_explicit(self):
        assert build_audio_selector("original") == "ba"

    def test_m4a(self):
        assert build_audio_selector("m4a") == "ba[ext=m4a]/ba"

    def test_opus(self):
        assert build_audio_selector("opus") == "ba[ext=webm]/ba"

    def test_mp3(self):
        # Selector is the same raw `ba`; the post-processor (added by
        # downloader.py) does the re-encode. Selector stays minimal.
        assert build_audio_selector("mp3") == "ba"

    def test_unknown_format_raises(self):
        with pytest.raises(ValueError, match="audio format"):
            build_audio_selector("flac")


class TestAudioFormatsSet:
    def test_set_contains_expected(self):
        assert AUDIO_FORMATS == {"original", "m4a", "opus", "mp3"}

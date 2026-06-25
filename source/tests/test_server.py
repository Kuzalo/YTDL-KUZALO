"""Unit tests for pure helpers in server.py (no Flask app / network involved)."""

from ytdl_kuzalo.server import _final_filepath


def test_final_filepath_prefers_last_requested_download():
    """mp3 mode: the converted .mp3 is the last requested_downloads entry."""
    info = {"requested_downloads": [{"filepath": "song.mp3"}]}
    assert _final_filepath(info) == "song.mp3"


def test_final_filepath_picks_last_when_multiple():
    info = {"requested_downloads": [{"filepath": "a.webm"}, {"filepath": "b.mp3"}]}
    assert _final_filepath(info) == "b.mp3"


def test_final_filepath_falls_back_to_filename_key():
    info = {"requested_downloads": [{"_filename": "fallback.mp3"}]}
    assert _final_filepath(info) == "fallback.mp3"


def test_final_filepath_skips_entries_without_path():
    info = {"requested_downloads": [{"filepath": "real.mp3"}, {}]}
    assert _final_filepath(info) == "real.mp3"


def test_final_filepath_uses_top_level_when_no_requested_downloads():
    assert _final_filepath({"filepath": "top.mp4"}) == "top.mp4"


def test_final_filepath_none_for_empty_or_missing():
    assert _final_filepath(None) is None
    assert _final_filepath({}) is None
    assert _final_filepath({"requested_downloads": []}) is None

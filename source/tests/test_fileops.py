"""Unit tests for _fileops: retry-on-transient-lock rename helpers."""

import os

import pytest

from ytdl_kuzalo import _fileops


def _winerror(code: int) -> PermissionError:
    exc = PermissionError("locked")
    exc.winerror = code
    return exc


def test_replace_with_retry_succeeds_after_transient_locks():
    """A file briefly locked by AV (WinError 5) is retried until the rename wins."""
    calls: list[tuple] = []
    sleeps: list[float] = []

    def fake_replace(src, dst, *a, **k):
        calls.append((src, dst))
        if len(calls) < 3:
            raise _winerror(5)  # access denied for the first two attempts
        return None

    _fileops.replace_with_retry(
        "a.temp.mp3", "a.mp3",
        _replace=fake_replace, _sleep=sleeps.append, base_delay=0.01,
    )

    assert len(calls) == 3          # failed twice, then succeeded
    assert len(sleeps) == 2         # backoff before each of the two retries
    assert sleeps == [0.01, 0.02]   # exponential


def test_replace_with_retry_retries_sharing_violation():
    """WinError 32 (file in use) is also treated as a transient lock."""
    calls: list[int] = []

    def fake_replace(src, dst, *a, **k):
        calls.append(1)
        if len(calls) < 2:
            raise _winerror(32)
        return None

    _fileops.replace_with_retry("x", "y", _replace=fake_replace, _sleep=lambda _: None, base_delay=0)
    assert len(calls) == 2


def test_replace_with_retry_reraises_non_lock_immediately():
    """A non-lock PermissionError is not retried — it propagates at once."""
    calls: list[int] = []
    sleeps: list[float] = []

    def fake_replace(src, dst, *a, **k):
        calls.append(1)
        raise _winerror(1)  # ERROR_INVALID_FUNCTION — not a transient lock

    with pytest.raises(PermissionError):
        _fileops.replace_with_retry("a", "b", _replace=fake_replace, _sleep=sleeps.append)

    assert len(calls) == 1          # no retry
    assert sleeps == []


def test_replace_with_retry_gives_up_after_attempts():
    """A persistent lock eventually re-raises instead of looping forever."""
    calls: list[int] = []
    sleeps: list[float] = []

    def fake_replace(src, dst, *a, **k):
        calls.append(1)
        raise _winerror(5)

    with pytest.raises(PermissionError):
        _fileops.replace_with_retry(
            "a", "b", _replace=fake_replace, _sleep=sleeps.append,
            attempts=4, base_delay=0.01,
        )

    assert len(calls) == 4          # all attempts used
    assert len(sleeps) == 3         # slept between, not after the last


def test_replace_with_retry_forwards_args_and_returns():
    """Positional/keyword args pass through to the wrapped replace."""
    seen: dict = {}

    def fake_replace(src, dst, *a, **k):
        seen["args"] = (src, dst, a, k)
        return "ok"

    result = _fileops.replace_with_retry("s", "d", src_dir_fd=3, _replace=fake_replace)
    assert result == "ok"
    assert seen["args"] == ("s", "d", (), {"src_dir_fd": 3})


def test_tolerate_context_patches_and_restores():
    original = os.replace
    with _fileops.tolerate_transient_file_locks():
        assert os.replace is not original
    assert os.replace is original


def test_tolerate_context_restores_on_exception():
    original = os.replace
    with pytest.raises(RuntimeError):
        with _fileops.tolerate_transient_file_locks():
            raise RuntimeError("boom")
    assert os.replace is original


def test_tolerate_context_real_rename_survives_transient_lock(tmp_path, monkeypatch):
    """Inside the context, a real os.replace call retries through a flaky lock."""
    src = tmp_path / "a.temp.mp3"
    dst = tmp_path / "a.mp3"
    src.write_text("audio")

    real_replace = os.replace
    state = {"n": 0}

    def flaky(s, d, *a, **k):
        state["n"] += 1
        if state["n"] == 1:
            raise _winerror(5)  # AV holds the file open on the first try
        return real_replace(s, d, *a, **k)

    monkeypatch.setattr(os, "replace", flaky)

    with _fileops.tolerate_transient_file_locks():
        # base_delay default is 0.2s; the single retry keeps the test sub-second
        os.replace(str(src), str(dst))

    assert dst.read_text() == "audio"
    assert not src.exists()
    assert state["n"] == 2  # one failure, one success

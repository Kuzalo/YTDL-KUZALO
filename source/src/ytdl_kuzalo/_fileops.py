"""Filesystem helpers that tolerate Windows' transient file locks.

On Windows, antivirus scanners and the Search indexer open a file the instant
it is created — including the temp file ffmpeg writes during yt-dlp's audio
extraction / merge post-processing. If that lock is still held when yt-dlp
renames the temp file to its final name, the rename raises
``PermissionError`` with WinError 5 (access denied) or WinError 32 (sharing
violation), which fails the whole download.

yt-dlp performs these renames with a bare ``os.replace`` in its ffmpeg
post-processors, and (unlike the download file-opens) does not cover them with
its ``file_access_retries`` option. The locks clear within milliseconds, so a
short retry-with-backoff around ``os.replace`` resolves them without touching
yt-dlp. ``tolerate_transient_file_locks`` patches ``os.replace`` for the
duration of a download so every post-processor rename gets that retry.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

# WinError 5 = ERROR_ACCESS_DENIED (a scanner has the file open), 32 =
# ERROR_SHARING_VIOLATION (the file is still open by another process). Both are
# transient lock contention on a freshly written file, not a real permission
# problem, so they are worth retrying.
_TRANSIENT_WINERRORS = frozenset({5, 32})
_DEFAULT_ATTEMPTS = 5
# Exponential backoff: 0.2, 0.4, 0.8, 1.6 s between the 5 attempts (~3 s max).
_DEFAULT_BASE_DELAY = 0.2


def _is_transient_lock(exc: OSError) -> bool:
    return getattr(exc, "winerror", None) in _TRANSIENT_WINERRORS


def replace_with_retry(
    src: Any,
    dst: Any,
    *args: Any,
    _replace: Callable[..., Any] = os.replace,
    _sleep: Callable[[float], Any] = time.sleep,
    attempts: int = _DEFAULT_ATTEMPTS,
    base_delay: float = _DEFAULT_BASE_DELAY,
    **kwargs: Any,
) -> None:
    """``os.replace`` that retries transient Windows file-lock errors.

    Backs off exponentially between attempts. Errors that are not transient
    locks, and lock errors that survive the final attempt, propagate unchanged.
    ``_replace`` defaults to the real ``os.replace`` captured at import time, so
    it stays correct even while ``os.replace`` itself is patched to this
    function. ``_replace`` / ``_sleep`` are injectable for testing.
    """
    for attempt in range(attempts):
        try:
            return _replace(src, dst, *args, **kwargs)
        except PermissionError as exc:
            if not _is_transient_lock(exc) or attempt == attempts - 1:
                raise
            _sleep(base_delay * (2 ** attempt))
    return None  # pragma: no cover - loop always returns or raises


@contextmanager
def tolerate_transient_file_locks() -> Iterator[None]:
    """Make ``os.replace`` retry transient Windows file locks inside this block.

    yt-dlp's ffmpeg post-processors finalize their output with ``os.replace``;
    patching it process-wide for the duration of a download lets every such
    rename survive a momentary AV/indexer lock. The patched ``os.replace`` is a
    strict superset of the original (same behavior plus retries), so it is safe
    even for the rare concurrent rename. Restored on exit.
    """
    original = os.replace

    def _patched(src: Any, dst: Any, *args: Any, **kwargs: Any) -> Any:
        return replace_with_retry(src, dst, *args, _replace=original, **kwargs)

    os.replace = _patched  # type: ignore[assignment]
    try:
        yield
    finally:
        os.replace = original  # type: ignore[assignment]

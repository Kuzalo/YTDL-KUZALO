"""Runtime yt-dlp updater — keeps yt-dlp fresh inside the frozen bundle.

YouTube changes its format / anti-bot scheme every couple of weeks, which
breaks older yt-dlp with ``HTTP Error 403: Forbidden`` on the media download.
The PyInstaller bundle freezes yt-dlp and ships no pip, so it cannot self-update
the usual way. yt-dlp is pure Python, so this module downloads the latest
wheels from PyPI into a user-writable directory and places them first on
``sys.path``, shadowing the frozen copy. yt-dlp's native deps (Cryptodome,
brotli, certifi, requests, urllib3, websockets, mutagen) stay frozen and remain
import-compatible.

Layout (``~/.ytdl-kuzalo/runtime/``):
  active/   extracted ``yt_dlp/`` (+ ``yt_dlp_ejs/`` + ``*.dist-info/``), on
            sys.path at boot. Never written while running (Windows file lock).
  staged/   freshly downloaded update; promoted to active/ only at boot.

The frozen yt-dlp is the floor: if active/ is missing (first run, offline),
imports fall back to the baked-in copy and the app still works.

This module imports stdlib only at top level — never ``yt_dlp`` — so it is safe
to run *before* yt-dlp is imported (which is the whole point of ``activate``).
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import ssl
import sys
import threading
import time
import urllib.request
import zipfile
from io import BytesIO
from pathlib import Path

from ._paths import is_frozen

logger = logging.getLogger(__name__)

# PyPI distribution name -> import package name. yt-dlp is mandatory;
# yt-dlp-ejs (the bundled JS-challenge solver) is best-effort.
_PACKAGES: list[tuple[str, str]] = [
    ("yt-dlp", "yt_dlp"),
    ("yt-dlp-ejs", "yt_dlp_ejs"),
]

_PYPI_JSON = "https://pypi.org/pypi/{pkg}/json"
_USER_AGENT = "ytdl-kuzalo-updater/1.0"
_HTTP_TIMEOUT = 30

_INITIAL_DELAY = 30          # first freshness check, seconds after boot
_INTERVAL = 12 * 60 * 60     # subsequent checks, seconds

_VERSION_RE = re.compile(r"""__version__\s*=\s*['"]([^'"]+)['"]""")

_refresh_event = threading.Event()
_started = False


# ---------------------------------------------------------------- paths

def runtime_root() -> Path:
    """User-writable home for the vendored yt-dlp. Always under HOME."""
    return Path.home() / ".ytdl-kuzalo" / "runtime"


def _active_dir() -> Path:
    return runtime_root() / "active"


def _staged_dir() -> Path:
    return runtime_root() / "staged"


def _reexec_marker() -> Path:
    return runtime_root() / ".reexec-attempted"


def _already_reexeced(version: str) -> bool:
    """Did we already re-exec once for this version? Persisted across re-exec so a
    failing boot-promotion can't thrash the daemon into an endless restart loop."""
    try:
        return _reexec_marker().read_text(encoding="utf-8").strip() == version
    except (OSError, ValueError):
        return False


def _mark_reexeced(version: str) -> None:
    try:
        runtime_root().mkdir(parents=True, exist_ok=True)
        _reexec_marker().write_text(version, encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------- versions

def _read_pkg_version(base: Path, import_name: str) -> str | None:
    """Read ``__version__`` from ``<base>/<import_name>/version.py`` without importing."""
    vfile = base / import_name / "version.py"
    try:
        text = vfile.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None
    m = _VERSION_RE.search(text)
    return m.group(1) if m else None


def active_version() -> str | None:
    """yt-dlp version sitting in active/ on disk (may differ from the loaded one)."""
    return _read_pkg_version(_active_dir(), "yt_dlp")


def current_version() -> str | None:
    """Version of the yt-dlp actually imported in this process (for /health)."""
    try:
        import yt_dlp  # noqa: PLC0415 — lazy on purpose; only after activate()
        return getattr(yt_dlp.version, "__version__", None)
    except Exception:  # noqa: BLE001
        return None


def _ver_key(v: str) -> tuple:
    """yt-dlp versions are date-based (2026.03.17) — compare numerically, tolerant."""
    parts = re.split(r"[.\-+]", v)
    key: list[int] = []
    for p in parts:
        m = re.match(r"\d+", p)
        key.append(int(m.group()) if m else 0)
    return tuple(key)


def _is_newer(candidate: str | None, base: str | None) -> bool:
    if not candidate:
        return False
    if not base:
        return True
    try:
        return _ver_key(candidate) > _ver_key(base)
    except Exception:  # noqa: BLE001
        return candidate != base


# ---------------------------------------------------------------- network

def _ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    try:  # prefer bundled certifi when present (frozen Windows)
        import certifi  # noqa: PLC0415

        ctx.load_verify_locations(certifi.where())
    except Exception:  # noqa: BLE001
        pass
    return ctx


def _http_get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": _USER_AGENT})
    with urllib.request.urlopen(req, timeout=_HTTP_TIMEOUT, context=_ssl_context()) as r:
        return r.read()


def _latest_wheel(pkg: str) -> tuple[str, str] | None:
    """Return (version, wheel_url) for the latest stable release on PyPI, or None."""
    try:
        data = json.loads(_http_get(_PYPI_JSON.format(pkg=pkg)).decode("utf-8"))
    except Exception as e:  # noqa: BLE001
        logger.warning("updater: PyPI metadata fetch failed for %s: %s", pkg, e)
        return None
    version = (data.get("info") or {}).get("version")
    files = data.get("urls") or []
    wheel = None
    for f in files:
        fn = f.get("filename", "")
        if f.get("packagetype") == "bdist_wheel" and fn.endswith(".whl") and "none-any" in fn:
            wheel = f.get("url")
            break
    if not version or not wheel:
        return None
    return version, wheel


# ---------------------------------------------------------------- extract / stage

def _extract_wheel(data: bytes, dest: Path) -> None:
    """Unzip a wheel's contents into dest (the wheel root holds the package dir)."""
    with zipfile.ZipFile(BytesIO(data)) as zf:
        zf.extractall(dest)


def stage_latest(packages: list[tuple[str, str]] | None = None) -> str | None:
    """Download the latest wheels into staged/. Returns the staged yt-dlp version.

    Fail-soft: any error returns None without disturbing a working active/.
    """
    packages = packages or _PACKAGES
    root = runtime_root()
    root.mkdir(parents=True, exist_ok=True)
    build = root / ".build"
    if build.exists():
        shutil.rmtree(build, ignore_errors=True)
    build.mkdir(parents=True, exist_ok=True)

    yt_version: str | None = None
    for pkg, import_name in packages:
        latest = _latest_wheel(pkg)
        if latest is None:
            if import_name == "yt_dlp":
                shutil.rmtree(build, ignore_errors=True)
                return None  # mandatory package unavailable -> abort
            continue          # optional (ejs) -> skip
        version, url = latest
        try:
            _extract_wheel(_http_get(url), build)
        except Exception as e:  # noqa: BLE001
            logger.warning("updater: download/extract failed for %s: %s", pkg, e)
            if import_name == "yt_dlp":
                shutil.rmtree(build, ignore_errors=True)
                return None
            continue
        if import_name == "yt_dlp":
            yt_version = version

    if not (build / "yt_dlp" / "__init__.py").is_file():
        shutil.rmtree(build, ignore_errors=True)
        return None

    staged = _staged_dir()
    if staged.exists():
        shutil.rmtree(staged, ignore_errors=True)
    try:
        os.replace(build, staged)
    except OSError:
        shutil.rmtree(build, ignore_errors=True)
        return None
    logger.info("updater: staged yt-dlp %s", yt_version)
    return yt_version


def promote_staged() -> str | None:
    """If staged/ holds a newer yt-dlp than active/, make it the new active/.

    Safe to call at boot only — active/ must not be import-locked. Best-effort:
    returns the promoted version, or None if nothing was promoted.
    """
    staged, active = _staged_dir(), _active_dir()
    staged_ver = _read_pkg_version(staged, "yt_dlp")
    if not staged_ver:
        return None
    if not _is_newer(staged_ver, _read_pkg_version(active, "yt_dlp")):
        shutil.rmtree(staged, ignore_errors=True)
        return None

    old = active.parent / ".active-old"
    try:
        shutil.rmtree(old, ignore_errors=True)
        if active.exists():
            os.replace(active, old)        # may fail if a stray process locks it
        os.replace(staged, active)
    except OSError as e:
        logger.warning("updater: promote failed: %s", e)
        # restore previous active if we moved it out
        if not active.exists() and old.exists():
            try:
                os.replace(old, active)
            except OSError:
                pass
        return None
    shutil.rmtree(old, ignore_errors=True)
    logger.info("updater: promoted yt-dlp %s to active", staged_ver)
    return staged_ver


def activate() -> str | None:
    """Put active/ first on sys.path so its yt-dlp shadows the frozen copy."""
    active = _active_dir()
    if not (active / "yt_dlp" / "__init__.py").is_file():
        return None
    p = str(active)
    if p not in sys.path:
        sys.path.insert(0, p)
    return _read_pkg_version(active, "yt_dlp")


# ---------------------------------------------------------------- background loop

def request_refresh_now() -> None:
    """Nudge the background thread to check for an update immediately (403 self-heal)."""
    _refresh_event.set()


def start_background_refresh(is_busy) -> None:
    """Spawn the daemon thread that keeps yt-dlp fresh. Idempotent.

    ``is_busy`` is a 0-arg callable returning True while a download runs, so the
    re-exec only happens between jobs.
    """
    global _started
    if _started:
        return
    _started = True
    threading.Thread(
        target=_refresh_loop, args=(is_busy,), name="ytdlp-updater", daemon=True
    ).start()


def _refresh_loop(is_busy) -> None:
    delay = _INITIAL_DELAY
    while True:
        _refresh_event.wait(timeout=delay)
        _refresh_event.clear()
        delay = _INTERVAL
        try:
            staged_ver = stage_latest()
        except Exception as e:  # noqa: BLE001
            logger.warning("updater: refresh failed: %s", e)
            continue
        if not staged_ver:
            continue
        if not _is_newer(staged_ver, current_version()):
            continue
        # A newer yt-dlp is staged. Apply it in-session via re-exec (frozen only;
        # in source mode it simply applies on the next manual restart).
        if is_frozen():
            _reexec_when_idle(is_busy, staged_ver)


def _reexec_when_idle(is_busy, staged_ver: str, idle_timeout: int = 3600) -> None:
    """Wait for the daemon to go idle, then replace the process so boot reloads yt-dlp."""
    if _already_reexeced(staged_ver):
        # We restarted once for this version and the loaded version still hasn't
        # advanced -> boot-promotion is failing. Stop, don't thrash. The staged
        # copy still applies at the next natural restart/login.
        return
    waited = 0
    while is_busy() and waited < idle_timeout:
        time.sleep(5)
        waited += 5
    if is_busy():
        return  # still busy after the cap — try again next cycle
    _mark_reexeced(staged_ver)
    logger.info("updater: re-exec to load yt-dlp %s", staged_ver)
    try:
        os.execv(sys.executable, [sys.executable, *sys.argv[1:]])
    except Exception as e:  # noqa: BLE001
        # Re-exec failed; the staged update still applies at the next login.
        logger.warning("updater: re-exec failed (will apply next start): %s", e)

"""Tests for the runtime yt-dlp updater. No network: PyPI/HTTP is monkeypatched."""

from __future__ import annotations

import io
import json
import sys
import zipfile

import pytest

from ytdl_kuzalo import updater


# ---------------------------------------------------------------- helpers

def _make_wheel(import_name: str, version: str) -> bytes:
    """Build an in-memory wheel zip holding <import_name>/{__init__,version}.py."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(f"{import_name}/__init__.py", "from .version import __version__\n")
        zf.writestr(f"{import_name}/version.py", f'__version__ = "{version}"\n')
        zf.writestr(f"{import_name}-{version}.dist-info/METADATA", f"Version: {version}\n")
    return buf.getvalue()


def _pypi_json(version: str, wheel_name: str) -> bytes:
    return json.dumps({
        "info": {"version": version},
        "urls": [
            {"packagetype": "sdist", "filename": f"pkg-{version}.tar.gz",
             "url": "https://example/sdist"},
            {"packagetype": "bdist_wheel", "filename": wheel_name,
             "url": f"https://example/{wheel_name}"},
        ],
    }).encode()


@pytest.fixture
def vendor(tmp_path, monkeypatch):
    """Point the updater's runtime root at a temp dir."""
    root = tmp_path / "runtime"
    monkeypatch.setattr(updater, "runtime_root", lambda: root)
    return root


# ---------------------------------------------------------------- version logic

@pytest.mark.parametrize("a,b,expected", [
    ("2026.06.20", "2026.03.17", True),
    ("2026.03.17", "2026.06.20", False),
    ("2026.06.20", "2026.06.20", False),
    ("2026.6.2", "2026.06.20", False),   # numeric, not lexical
    ("2026.10.1", "2026.9.30", True),
    ("2026.03.17", None, True),
    (None, "2026.03.17", False),
])
def test_is_newer(a, b, expected):
    assert updater._is_newer(a, b) is expected


def test_read_pkg_version(tmp_path):
    pkg = tmp_path / "yt_dlp"
    pkg.mkdir()
    (pkg / "version.py").write_text('__version__ = "2026.06.20"\n', encoding="utf-8")
    assert updater._read_pkg_version(tmp_path, "yt_dlp") == "2026.06.20"


def test_read_pkg_version_missing(tmp_path):
    assert updater._read_pkg_version(tmp_path, "yt_dlp") is None


# ---------------------------------------------------------------- wheel selection

def test_latest_wheel_picks_none_any(monkeypatch):
    monkeypatch.setattr(
        updater, "_http_get",
        lambda url: _pypi_json("2026.06.20", "yt_dlp-2026.06.20-py3-none-any.whl"),
    )
    assert updater._latest_wheel("yt-dlp") == (
        "2026.06.20", "https://example/yt_dlp-2026.06.20-py3-none-any.whl"
    )


def test_latest_wheel_none_on_error(monkeypatch):
    def boom(url):
        raise OSError("network down")
    monkeypatch.setattr(updater, "_http_get", boom)
    assert updater._latest_wheel("yt-dlp") is None


# ---------------------------------------------------------------- stage

def test_stage_latest_extracts_into_staged(vendor, monkeypatch):
    wheel = _make_wheel("yt_dlp", "2026.06.20")

    def fake_get(url):
        if url.endswith("/json"):
            return _pypi_json("2026.06.20", "yt_dlp-2026.06.20-py3-none-any.whl")
        return wheel
    monkeypatch.setattr(updater, "_http_get", fake_get)

    ver = updater.stage_latest(packages=[("yt-dlp", "yt_dlp")])
    assert ver == "2026.06.20"
    staged = vendor / "staged"
    assert (staged / "yt_dlp" / "__init__.py").is_file()
    assert updater._read_pkg_version(staged, "yt_dlp") == "2026.06.20"


def test_stage_latest_aborts_when_ytdlp_unavailable(vendor, monkeypatch):
    monkeypatch.setattr(updater, "_latest_wheel", lambda pkg: None)
    assert updater.stage_latest(packages=[("yt-dlp", "yt_dlp")]) is None
    assert not (vendor / "staged").exists()


# ---------------------------------------------------------------- promote

def _seed(dirpath, version):
    pkg = dirpath / "yt_dlp"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("from .version import __version__\n", encoding="utf-8")
    (pkg / "version.py").write_text(f'__version__ = "{version}"\n', encoding="utf-8")


def test_promote_replaces_older_active(vendor):
    _seed(vendor / "active", "2026.03.17")
    _seed(vendor / "staged", "2026.06.20")
    assert updater.promote_staged() == "2026.06.20"
    assert updater._read_pkg_version(vendor / "active", "yt_dlp") == "2026.06.20"
    assert not (vendor / "staged").exists()


def test_promote_skips_when_not_newer(vendor):
    _seed(vendor / "active", "2026.06.20")
    _seed(vendor / "staged", "2026.03.17")
    assert updater.promote_staged() is None
    assert updater._read_pkg_version(vendor / "active", "yt_dlp") == "2026.06.20"
    assert not (vendor / "staged").exists()  # stale staged is dropped


def test_promote_into_empty_active(vendor):
    _seed(vendor / "staged", "2026.06.20")
    assert updater.promote_staged() == "2026.06.20"
    assert updater._read_pkg_version(vendor / "active", "yt_dlp") == "2026.06.20"


def test_promote_noop_without_staged(vendor):
    assert updater.promote_staged() is None


# ---------------------------------------------------------------- activate

def test_activate_prepends_sys_path(vendor):
    _seed(vendor / "active", "2026.06.20")
    original = list(sys.path)
    try:
        assert updater.activate() == "2026.06.20"
        assert sys.path[0] == str(vendor / "active")
    finally:
        sys.path[:] = original


def test_activate_noop_without_active(vendor):
    original = list(sys.path)
    try:
        assert updater.activate() is None
        assert sys.path == original
    finally:
        sys.path[:] = original


# ---------------------------------------------------------------- re-exec

def test_reexec_when_idle_execs(vendor, monkeypatch):
    calls = []
    monkeypatch.setattr(updater.os, "execv", lambda *a: calls.append(a))
    monkeypatch.setattr(updater.time, "sleep", lambda s: None)
    updater._reexec_when_idle(lambda: False, "2099.1.1")
    assert calls, "execv should fire when idle"
    assert updater._already_reexeced("2099.1.1")


def test_reexec_when_idle_skips_while_busy(vendor, monkeypatch):
    calls = []
    monkeypatch.setattr(updater.os, "execv", lambda *a: calls.append(a))
    monkeypatch.setattr(updater.time, "sleep", lambda s: None)
    updater._reexec_when_idle(lambda: True, "2099.2.2", idle_timeout=10)
    assert not calls, "must never re-exec while a download runs"
    assert not updater._already_reexeced("2099.2.2")


def test_reexec_skips_when_already_attempted(vendor, monkeypatch):
    """Loop guard: a second re-exec for the same version (boot-promotion stuck)
    must not fire — otherwise a console=False daemon would restart endlessly."""
    calls = []
    monkeypatch.setattr(updater.os, "execv", lambda *a: calls.append(a))
    monkeypatch.setattr(updater.time, "sleep", lambda s: None)
    updater._mark_reexeced("2099.3.3")
    updater._reexec_when_idle(lambda: False, "2099.3.3")
    assert not calls, "must not re-exec twice for the same version"

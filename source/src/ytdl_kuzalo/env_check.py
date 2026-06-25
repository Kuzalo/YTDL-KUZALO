"""Verify required runtime dependencies (yt-dlp, ffmpeg, ffprobe, deno)."""

from __future__ import annotations

import shutil
from dataclasses import dataclass
from importlib.metadata import PackageNotFoundError, version as pkg_version
from pathlib import Path

from packaging.version import InvalidVersion, Version
from rich.console import Console
from rich.table import Table

from ._paths import bundled_bin_dir, is_frozen


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str
    install_hint: str | None = None


@dataclass(frozen=True)
class EnvReport:
    results: list[CheckResult]

    @property
    def all_ok(self) -> bool:
        return all(r.ok for r in self.results)


def _check_ytdlp(min_version: str) -> CheckResult:
    try:
        actual = pkg_version("yt-dlp")
    except PackageNotFoundError:
        # Frozen bundle: PyInstaller collects yt_dlp into the PYZ without its
        # .dist-info, so importlib.metadata can't see it. Fall back to the
        # imported module's own version string (also reflects a runtime update).
        try:
            import yt_dlp  # noqa: PLC0415

            actual = getattr(yt_dlp.version, "__version__", None)
        except Exception:  # noqa: BLE001
            actual = None
        if not actual:
            return CheckResult(
                name="yt-dlp",
                ok=False,
                detail="not installed",
                install_hint='python -m pip install "yt-dlp[default]"',
            )

    try:
        if Version(actual) >= Version(min_version):
            return CheckResult("yt-dlp", True, f"v{actual}")
    except InvalidVersion:
        pass

    return CheckResult(
        name="yt-dlp",
        ok=False,
        detail=f"v{actual} (need >= {min_version})",
        install_hint='python -m pip install -U "yt-dlp[default]"',
    )


def _resolve_binary(name: str) -> Path | None:
    """Look in <app_dir>/bin/ first (bundled by installer), then PATH."""
    bin_dir = bundled_bin_dir()
    if bin_dir is not None:
        for ext in (".exe", ""):
            candidate = bin_dir / f"{name}{ext}"
            if candidate.is_file():
                return candidate
    found = shutil.which(name)
    return Path(found) if found else None


def _check_binary(name: str, install_hint: str) -> CheckResult:
    resolved = _resolve_binary(name)
    if resolved is not None:
        return CheckResult(name, True, str(resolved))
    if is_frozen():
        # In a frozen install, missing binaries means the installer didn't drop
        # them in <app_dir>/bin/. The "install hint" should point users to
        # reinstall, not run winget.
        return CheckResult(name, False, "not bundled", "Reinstall YTDL-Kuzalo")
    return CheckResult(name, False, "not in PATH", install_hint)


def check_environment(min_ytdlp_version: str = "2025.11.12") -> EnvReport:
    """Run all dependency checks and return a structured report."""
    return EnvReport(
        results=[
            _check_ytdlp(min_ytdlp_version),
            _check_binary("ffmpeg", "winget install Gyan.FFmpeg"),
            _check_binary("ffprobe", "winget install Gyan.FFmpeg"),
            _check_binary("deno", "winget install DenoLand.Deno"),
        ]
    )


def render_report(report: EnvReport, console: Console) -> None:
    """Render the env check report as a Rich table, with install hints if anything is missing."""
    table = Table(title="Environment check", show_lines=False)
    table.add_column("Dependency", style="bold")
    table.add_column("Status")
    table.add_column("Detail")
    for r in report.results:
        status = "[green]OK[/]" if r.ok else "[red]MISSING[/]"
        table.add_row(r.name, status, r.detail)
    console.print(table)

    if not report.all_ok:
        console.print()
        console.print("[red]Missing dependencies. Install commands:[/]")
        for r in report.results:
            if not r.ok and r.install_hint:
                console.print(f"  [yellow]{r.name}[/]: [cyan]{r.install_hint}[/]")

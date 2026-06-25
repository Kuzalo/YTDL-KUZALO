"""Typer CLI for ytdl-kuzalo."""

from __future__ import annotations

import logging
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Annotated

import typer
import yt_dlp
from rich.console import Console

from .config import DEFAULT_CONFIG
from .downloader import (
    DownloadOptions,
    download_audio,
    download_full,
    download_video_only,
    list_formats,
)
from .env_check import check_environment, render_report

app = typer.Typer(
    name="ytdl-kuzalo",
    help="Local YouTube downloader. Preserves native quality, no re-encoding.",
    no_args_is_help=True,
    add_completion=False,
)

console = Console()
err_console = Console(stderr=True)


URLArg = Annotated[str, typer.Argument(help="YouTube URL.")]
QualityOpt = Annotated[
    str,
    typer.Option(
        "--quality", "-q",
        help="Max quality: best, 4k, 1440p, 1080p, 720p, 480p.",
    ),
]
OutputDirOpt = Annotated[
    Path | None,
    typer.Option(
        "--output-dir", "-o",
        help="Override default output directory.",
    ),
]
CookiesOpt = Annotated[
    str | None,
    typer.Option(
        "--cookies-from-browser",
        help="Browser to load cookies from: firefox, chrome, edge.",
    ),
]
ListFormatsOpt = Annotated[
    bool,
    typer.Option(
        "--list-formats",
        help="List available formats only, do not download.",
    ),
]
CodecOpt = Annotated[
    str,
    typer.Option(
        "--codec",
        help="Video codec choice: original (best, native container) or h264 (.mp4 + AAC).",
    ),
]
AudioFmtOpt = Annotated[
    str,
    typer.Option(
        "--format", "-f",
        help="Audio format: original (native, default), m4a (remux), opus (remux), mp3 (re-encoded 320k).",
    ),
]


def _setup_logging() -> None:
    """Configure file logging. Robust to permission errors so the server
    can still boot when started from a write-protected cwd (e.g. Windows
    autostart launches with cwd = C:\\Windows\\System32)."""
    root = logging.getLogger()
    root.setLevel(logging.WARNING)
    if any(isinstance(h, logging.FileHandler) for h in root.handlers):
        return  # already configured

    candidates = [
        DEFAULT_CONFIG.log_dir,                 # configured (default: <app_dir>/logs)
        Path.home() / ".ytdl-kuzalo" / "logs",  # always writeable fallback
    ]

    handler: logging.FileHandler | None = None
    for log_dir in candidates:
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
            log_file = log_dir / f"ytdl-kuzalo-{datetime.now():%Y-%m-%d}.log"
            handler = logging.FileHandler(log_file, encoding="utf-8")
            break
        except (PermissionError, OSError):
            continue

    if handler is None:
        return  # No writable location found; continue without file logging.

    handler.setLevel(logging.WARNING)
    handler.setFormatter(
        logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    )
    root.addHandler(handler)


def _ensure_env() -> None:
    report = check_environment(DEFAULT_CONFIG.min_ytdlp_version)
    if not report.all_ok:
        render_report(report, err_console)
        raise typer.Exit(code=1)


def _handle_download(action) -> None:
    """Run a download function with friendly error mapping."""
    try:
        action()
    except yt_dlp.utils.DownloadError as e:
        msg = str(e).lower()
        if "private video" in msg or "members-only" in msg or "join this channel" in msg:
            err_console.print(
                "[red]Video is private or members-only.[/] "
                "Try [cyan]--cookies-from-browser firefox[/]."
            )
        elif "video unavailable" in msg or "removed" in msg or "deleted" in msg:
            err_console.print("[red]Video is unavailable, removed, or deleted.[/]")
        elif "is not a valid url" in msg or "unsupported url" in msg:
            err_console.print("[red]Invalid or unsupported URL.[/]")
        elif "name resolution" in msg or "network" in msg or "connection" in msg:
            err_console.print("[red]Network error.[/] Check your internet connection.")
        elif "requested format is not available" in msg:
            err_console.print(
                "[red]Requested format unavailable.[/] "
                "Try [cyan]--quality best[/] or check [cyan]--list-formats[/]."
            )
        else:
            err_console.print(f"[red]Download failed:[/] {e}")
        logging.getLogger(__name__).warning("DownloadError: %s", e)
        raise typer.Exit(code=2) from e
    except KeyboardInterrupt:
        err_console.print("\n[yellow]Interrupted by user.[/]")
        raise typer.Exit(code=130) from None
    except Exception as e:  # noqa: BLE001
        err_console.print(f"[red]Unexpected error:[/] {e}")
        logging.getLogger(__name__).exception("Unexpected error")
        err_console.print(f"[dim]Full log: {DEFAULT_CONFIG.log_dir.resolve()}[/]")
        raise typer.Exit(code=1) from e


@app.command()
def video(
    url: URLArg,
    quality: QualityOpt = "best",
    codec: CodecOpt = "original",
    output_dir: OutputDirOpt = None,
    cookies_from_browser: CookiesOpt = None,
    list_formats_only: ListFormatsOpt = False,
) -> None:
    """Download video stream only (no audio), best native quality."""
    _setup_logging()
    _ensure_env()
    if list_formats_only:
        _handle_download(lambda: list_formats(url, cookies_from_browser))
        return
    opts = DownloadOptions(
        output_dir=output_dir,
        quality=quality,
        codec=codec,
        cookies_from_browser=cookies_from_browser,
    )
    _handle_download(lambda: download_video_only(url, opts, console=console))


@app.command()
def audio(
    url: URLArg,
    audio_format: AudioFmtOpt = "original",
    output_dir: OutputDirOpt = None,
    cookies_from_browser: CookiesOpt = None,
    list_formats_only: ListFormatsOpt = False,
) -> None:
    """Download audio only. original = native container. mp3 = re-encoded 320k."""
    _setup_logging()
    _ensure_env()
    if list_formats_only:
        _handle_download(lambda: list_formats(url, cookies_from_browser))
        return
    opts = DownloadOptions(
        output_dir=output_dir,
        audio_format=audio_format,
        cookies_from_browser=cookies_from_browser,
    )
    _handle_download(lambda: download_audio(url, opts, console=console))


@app.command()
def get(
    url: URLArg,
    quality: QualityOpt = "best",
    codec: CodecOpt = "original",
    container: Annotated[
        str | None,
        typer.Option(
            "--container",
            help="Force output container: mp4, mkv, webm. Default: native (depends on codec).",
        ),
    ] = None,
    output_dir: OutputDirOpt = None,
    cookies_from_browser: CookiesOpt = None,
    list_formats_only: ListFormatsOpt = False,
) -> None:
    """Download video + audio merged (default mode)."""
    _setup_logging()
    _ensure_env()
    if list_formats_only:
        _handle_download(lambda: list_formats(url, cookies_from_browser))
        return
    opts = DownloadOptions(
        output_dir=output_dir,
        quality=quality,
        codec=codec,
        container=container,
        cookies_from_browser=cookies_from_browser,
    )
    _handle_download(lambda: download_full(url, opts, console=console))


@app.command()
def doctor() -> None:
    """Check that all required dependencies are installed and visible."""
    report = check_environment(DEFAULT_CONFIG.min_ytdlp_version)
    render_report(report, console)
    if not report.all_ok:
        raise typer.Exit(code=1)


@app.command()
def update() -> None:
    """Self-update yt-dlp to the latest version."""
    from ._paths import is_frozen

    if is_frozen():
        # No pip in the frozen bundle: download the latest yt-dlp wheel into the
        # writable runtime dir. The running daemon also does this automatically.
        from . import updater

        console.print("[cyan]Updating yt-dlp...[/]")
        version = updater.stage_latest()
        if not version:
            err_console.print("[red]Update failed (network or PyPI unavailable).[/]")
            raise typer.Exit(code=1)
        if updater.promote_staged():
            console.print(f"[green]yt-dlp updated to {version}.[/]")
        else:
            console.print(
                f"[green]yt-dlp {version} staged.[/] "
                "Restart the daemon (or log out/in) to load it."
            )
        return

    console.print("[cyan]Updating yt-dlp...[/]")
    result = subprocess.run(
        [sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default]"],
        check=False,
    )
    if result.returncode != 0:
        err_console.print("[red]Update failed.[/]")
        raise typer.Exit(code=result.returncode)
    console.print("[green]yt-dlp updated successfully.[/]")


@app.command(name="install-autostart")
def install_autostart(
    output_dir: Annotated[
        Path | None,
        typer.Option(
            "--output-dir", "-o",
            help="Where downloads go. Default: ~/Downloads/",
        ),
    ] = None,
    port: Annotated[int, typer.Option("--port", "-p", help="TCP port.")] = 7531,
) -> None:
    """Register the server to start silently at Windows login."""
    from . import autostart

    if not autostart.is_windows():
        err_console.print("[red]Autostart is only implemented for Windows.[/]")
        raise typer.Exit(code=1)

    out = (output_dir or autostart.default_output_dir()).resolve()
    try:
        path = autostart.install(out, port=port)
    except RuntimeError as e:
        err_console.print(f"[red]Install failed:[/] {e}")
        raise typer.Exit(code=1) from e

    console.print(f"[green]Autostart installed.[/]")
    console.print(f"  VBS script : [cyan]{path}[/]")
    console.print(f"  Output dir : [cyan]{out}[/]")
    console.print(f"  Port       : [cyan]{port}[/]")
    console.print()
    console.print("The server will start silently at every Windows login.")
    console.print("To start it [bold]now[/] without rebooting, double-click the VBS file or run:")
    console.print(f'  [yellow]wscript "{path}"[/]')
    console.print()
    console.print("To stop the server: double-click [cyan]stop_server.bat[/] at the project root.")


@app.command(name="uninstall-autostart")
def uninstall_autostart() -> None:
    """Remove the autostart entry."""
    from . import autostart

    if not autostart.is_windows():
        err_console.print("[red]Autostart is only implemented for Windows.[/]")
        raise typer.Exit(code=1)

    try:
        removed = autostart.uninstall()
    except RuntimeError as e:
        err_console.print(f"[red]Uninstall failed:[/] {e}")
        raise typer.Exit(code=1) from e

    if removed:
        console.print("[green]Autostart removed.[/]")
    else:
        console.print("[yellow]Autostart was not installed.[/]")


@app.command()
def serve(
    host: Annotated[str, typer.Option("--host", help="Bind address.")] = "127.0.0.1",
    port: Annotated[int, typer.Option("--port", "-p", help="TCP port.")] = 7531,
    output_dir: Annotated[
        Path | None,
        typer.Option(
            "--output-dir", "-o",
            help="Override the root downloads directory (absolute path recommended).",
        ),
    ] = None,
) -> None:
    """Run the local HTTP server used by the Firefox extension."""
    _setup_logging()
    _ensure_env()
    from . import config as config_mod
    from .server import run_server

    if output_dir is not None:
        # Replace the singleton DEFAULT_CONFIG so server.py picks it up.
        config_mod.DEFAULT_CONFIG = config_mod.Config(
            output_root=output_dir.resolve(),
            log_dir=DEFAULT_CONFIG.log_dir,
        )

    abs_root = config_mod.DEFAULT_CONFIG.output_root.resolve()
    console.print(
        f"[cyan]ytdl-kuzalo server[/] listening on "
        f"[bold]http://{host}:{port}[/]  (Ctrl+C to stop)"
    )
    console.print(f"[dim]Downloads → [bold]{abs_root}[/][/]")
    if host != "127.0.0.1":
        console.print(
            f"[yellow]Warning:[/] binding to {host} exposes the server beyond localhost."
        )
    try:
        run_server(host=host, port=port)
    except KeyboardInterrupt:
        console.print("\n[yellow]Server stopped.[/]")

"""yt-dlp wrappers using the Python API. No subprocess for downloads."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yt_dlp
from rich.console import Console
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

from ._fileops import tolerate_transient_file_locks
from .config import DEFAULT_CONFIG, Config
from .formats import (
    build_audio_selector,
    build_full_selector,
    build_video_only_selector,
)

logger = logging.getLogger(__name__)


@dataclass
class DownloadOptions:
    """User-facing knobs forwarded from the CLI / extension."""

    output_dir: Path | None = None
    quality: str = "best"
    audio_format: str = "original"   # was "m4a"; now matches the extension default
    codec: str = "original"          # NEW — "original" | "h264"
    container: str | None = None     # explicit override (CLI). None = honor codec's natural container.
    cookies_from_browser: str | None = None
    list_formats_only: bool = False


def _common_opts(output_template: str, opts: DownloadOptions) -> dict[str, Any]:
    common: dict[str, Any] = {
        "outtmpl": output_template,
        "noprogress": True,
        "quiet": True,
        "no_warnings": False,
        "ignoreerrors": False,
        # Always treat URLs as single videos. ?list=... params (especially RD* radio mixes)
        # would otherwise pull entire auto-generated playlists.
        "noplaylist": True,
        # "tv" client: avoids the HTTP 403 that the default/web client now hits on
        # high-quality GVS URLs (PO-token gated). See server.py for the full note.
        "extractor_args": {"youtube": {"player_client": ["tv"]}},
    }
    if opts.cookies_from_browser:
        common["cookiesfrombrowser"] = (opts.cookies_from_browser,)
    return common


def _stream_label(info: dict[str, Any]) -> str:
    vcodec = info.get("vcodec", "none")
    acodec = info.get("acodec", "none")
    if vcodec != "none" and acodec == "none":
        return "Video"
    if acodec != "none" and vcodec == "none":
        return "Audio"
    return "Media"


def _make_progress_hook(
    progress: Progress, task_id: TaskID, state: dict[str, Any]
) -> Callable[[dict[str, Any]], None]:
    def hook(d: dict[str, Any]) -> None:
        status = d.get("status")
        if status == "downloading":
            info = d.get("info_dict") or {}
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            downloaded = d.get("downloaded_bytes", 0)

            if total and total != state.get("current_total"):
                state["current_total"] = total
                label = _stream_label(info)
                progress.reset(task_id, total=total)
                progress.update(task_id, description=f"[cyan]{label}[/]")
            progress.update(task_id, completed=downloaded)
        elif status == "finished":
            fname = d.get("filename")
            if fname:
                state["last_file"] = fname
            progress.update(task_id, description="[yellow]Post-processing...[/]")
        elif status == "error":
            progress.update(task_id, description="[red]Error[/]")

    return hook


def _make_postprocessor_hook(
    progress: Progress, task_id: TaskID, state: dict[str, Any]
) -> Callable[[dict[str, Any]], None]:
    def hook(d: dict[str, Any]) -> None:
        status = d.get("status")
        pp = d.get("postprocessor", "")
        info = d.get("info_dict") or {}
        if status == "started":
            progress.update(task_id, description=f"[yellow]Post-processing ({pp})[/]")
        elif status == "finished":
            fp = info.get("filepath") or info.get("_filename")
            if fp:
                state["last_file"] = fp

    return hook


def _run_download(ydl_opts: dict[str, Any], url: str, console: Console) -> None:
    state: dict[str, Any] = {}
    progress = Progress(
        SpinnerColumn(),
        TextColumn("{task.description}"),
        BarColumn(),
        DownloadColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        console=console,
        transient=False,
    )
    with progress:
        task = progress.add_task("[cyan]Resolving...[/]", total=None)
        merged_opts = {
            **ydl_opts,
            "progress_hooks": [_make_progress_hook(progress, task, state)],
            "postprocessor_hooks": [_make_postprocessor_hook(progress, task, state)],
        }
        # tolerate_transient_file_locks: survive an AV/indexer lock on the
        # ffmpeg post-processor's final rename (e.g. .temp.mp3 -> .mp3) on Windows.
        with yt_dlp.YoutubeDL(merged_opts) as ydl, tolerate_transient_file_locks():
            ydl.download([url])
        progress.update(task, description="[green]Done[/]")

    final_file = state.get("last_file")
    if final_file:
        console.print(f"[green]Saved:[/] [cyan]{final_file}[/]")


def download_video_only(
    url: str,
    opts: DownloadOptions,
    config: Config = DEFAULT_CONFIG,
    console: Console | None = None,
) -> None:
    """Best video stream only, native container preserved (mp4 if codec=h264)."""
    console = console or Console()
    out_dir = opts.output_dir or config.output_root
    out_dir.mkdir(parents=True, exist_ok=True)
    template = str(out_dir / "%(title)s [%(id)s].%(ext)s")

    ydl_opts: dict[str, Any] = {
        **_common_opts(template, opts),
        "format": build_video_only_selector(opts.quality, opts.codec),
        "postprocessors": [{"key": "FFmpegMetadata"}],
    }
    _run_download(ydl_opts, url, console)


def download_audio(
    url: str,
    opts: DownloadOptions,
    config: Config = DEFAULT_CONFIG,
    console: Console | None = None,
) -> None:
    """Best audio stream. mp3 = re-encode 320k. original/m4a/opus = lossless remux."""
    console = console or Console()
    out_dir = opts.output_dir or config.output_root
    out_dir.mkdir(parents=True, exist_ok=True)
    template = str(out_dir / "%(title)s [%(id)s].%(ext)s")

    fmt = opts.audio_format.lower()
    postprocessors: list[dict[str, Any]] = []
    if fmt == "mp3":
        postprocessors.append({
            "key": "FFmpegExtractAudio",
            "preferredcodec": "mp3",
            "preferredquality": "320",
        })
    # "original": no audio post-processor at all. Native container preserved.
    postprocessors.append({"key": "FFmpegMetadata"})

    ydl_opts: dict[str, Any] = {
        **_common_opts(template, opts),
        "format": build_audio_selector(fmt),
        "postprocessors": postprocessors,
    }
    _run_download(ydl_opts, url, console)


def download_full(
    url: str,
    opts: DownloadOptions,
    config: Config = DEFAULT_CONFIG,
    console: Console | None = None,
) -> None:
    """Best video + best audio. codec=original keeps native container; codec=h264 forces mp4."""
    console = console or Console()
    out_dir = opts.output_dir or config.output_root
    out_dir.mkdir(parents=True, exist_ok=True)
    template = str(out_dir / "%(title)s [%(id)s].%(ext)s")

    # Container resolution:
    #   - explicit opts.container (CLI override) wins
    #   - codec=h264 -> forced mp4
    #   - codec=original -> don't pass merge_output_format (yt-dlp picks native)
    if opts.container:
        merge_format: str | None = opts.container.lower()
    elif opts.codec.lower() == "h264":
        merge_format = "mp4"
    else:
        merge_format = None

    # Thumbnail embed only works cleanly in mp4. Skip when target is unknown
    # (codec=original) or non-mp4 to avoid post-processor errors.
    embed_thumb = merge_format == "mp4"

    postprocessors: list[dict[str, Any]] = [{"key": "FFmpegMetadata"}]
    if embed_thumb:
        postprocessors.append({"key": "EmbedThumbnail"})

    ydl_opts: dict[str, Any] = {
        **_common_opts(template, opts),
        "format": build_full_selector(opts.quality, opts.codec),
        "writethumbnail": embed_thumb,
        "postprocessors": postprocessors,
    }
    if merge_format is not None:
        ydl_opts["merge_output_format"] = merge_format

    _run_download(ydl_opts, url, console)


def list_formats(url: str, cookies_from_browser: str | None = None) -> None:
    """Print yt-dlp's native format listing for a URL."""
    ydl_opts: dict[str, Any] = {
        "listformats": True,
        "quiet": False,
        # "tv" client: avoids the HTTP 403 that the default/web client now hits on
        # high-quality GVS URLs (PO-token gated). See server.py for the full note.
        "extractor_args": {"youtube": {"player_client": ["tv"]}},
    }
    if cookies_from_browser:
        ydl_opts["cookiesfrombrowser"] = (cookies_from_browser,)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.extract_info(url, download=False)

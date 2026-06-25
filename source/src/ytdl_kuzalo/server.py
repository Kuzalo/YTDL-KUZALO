"""Flask HTTP server exposing ytdl-kuzalo over a local API. Used by the Firefox extension.

Endpoints:
  GET  /health                     -> server status + busy flag
  POST /probe                      -> {url} -> {ok, formats: {full, video_only, audio_only}}
  POST /download                   -> {url, mode, ...} -> {ok, job_id}; 409 if busy
  GET  /events/<job_id>            -> Server-Sent Events stream
  POST /jobs/<job_id>/cancel       -> request cancellation of a running job
  POST /open-folder                -> {path} -> open Explorer at that file/folder
  POST /shutdown                   -> graceful server shutdown (used by stop_server.bat)
"""

from __future__ import annotations

import json
import logging
import os
import platform
import re
import subprocess
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from queue import Empty, Queue
from typing import Any

ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


def _clean_error(raw: str) -> tuple[str, str]:
    """Strip ANSI codes and translate yt-dlp errors into friendly messages.

    Returns (kind, message). `kind` is a stable token for the UI to react on.
    """
    clean = ANSI_ESCAPE.sub("", str(raw)).strip()
    low = clean.lower()
    if "sign in to confirm you" in low or "not a bot" in low:
        return (
            "bot-detection",
            "YouTube anti-bot triggered. Make sure you are logged into YouTube "
            "in Firefox, then retry. If it persists, slow down or wait a few minutes.",
        )
    if "private video" in low or "members-only" in low or "join this channel" in low:
        return ("auth-required", "Video is private or members-only. Cookies required.")
    if "video unavailable" in low or "removed" in low or "deleted" in low:
        return ("unavailable", "Video is unavailable, removed, or deleted.")
    if "unsupported url" in low or "is not a valid url" in low:
        return ("invalid-url", "Invalid or unsupported URL.")
    if "requested format is not available" in low:
        return ("no-format", "Requested format unavailable for this video.")
    if "http error 403" in low or "403: forbidden" in low:
        return (
            "stale-ytdlp",
            "Download blocked (HTTP 403). yt-dlp is likely outdated after a "
            "YouTube change — updating automatically in the background. "
            "Please retry in a few seconds.",
        )
    return ("download", clean[:500])

import yt_dlp
from flask import Flask, Response, jsonify, request, stream_with_context

from . import updater
from ._fileops import tolerate_transient_file_locks
from .config import DEFAULT_CONFIG
from .formats import (
    build_audio_selector,
    build_full_selector,
    build_video_only_selector,
)

logger = logging.getLogger(__name__)

VALID_MODES = {"full", "video", "audio"}
SSE_KEEPALIVE_SECONDS = 15

_lock = threading.Lock()
_current_job: dict[str, Any] | None = None


def get_busy() -> bool:
    """True while a download is running. The updater uses this to re-exec the
    daemon only when idle, never mid-download."""
    with _lock:
        return _current_job is not None


def _phase_from_codec(info: dict[str, Any]) -> str:
    vcodec = info.get("vcodec", "none")
    acodec = info.get("acodec", "none")
    if vcodec != "none" and acodec == "none":
        return "video"
    if acodec != "none" and vcodec == "none":
        return "audio"
    return "media"


def _check_cancelled(job: dict[str, Any]) -> None:
    if job.get("cancelled"):
        raise yt_dlp.utils.DownloadCancelled("Cancelled by user")


def _make_progress_hook(q: Queue, state: dict[str, Any], job: dict[str, Any]):
    def hook(d: dict[str, Any]) -> None:
        _check_cancelled(job)
        status = d.get("status")
        if status == "downloading":
            info = d.get("info_dict") or {}
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes", 0)
            percent = round(downloaded / total * 100, 1) if total else 0.0
            q.put({
                "type": "progress",
                "phase": _phase_from_codec(info),
                "percent": percent,
                "downloaded_bytes": downloaded,
                "total_bytes": total,
                "speed_mbps": round((d.get("speed") or 0) / 1_000_000, 2),
                "eta_sec": d.get("eta") or 0,
            })
        elif status == "finished":
            fname = d.get("filename")
            if fname:
                state["last_file"] = fname

    return hook


def _make_pp_hook(q: Queue, state: dict[str, Any], job: dict[str, Any]):
    def hook(d: dict[str, Any]) -> None:
        _check_cancelled(job)
        status = d.get("status")
        pp = d.get("postprocessor", "")
        info = d.get("info_dict") or {}
        if status == "started":
            q.put({"type": "post-process", "step": pp})
        elif status == "finished":
            fp = info.get("filepath") or info.get("_filename")
            if fp:
                state["last_file"] = fp

    return hook


def _build_ydl_opts(
    mode: str,
    url: str,
    quality: str,
    codec: str,
    container: str | None,
    audio_format: str,
    cookies_from_browser: str | None,
    q: Queue,
    state: dict[str, Any],
    job: dict[str, Any],
) -> dict[str, Any]:
    cfg = DEFAULT_CONFIG
    out_dir = cfg.output_root
    out_dir.mkdir(parents=True, exist_ok=True)
    template = str(out_dir / "%(title)s [%(id)s].%(ext)s")

    base: dict[str, Any] = {
        "outtmpl": template,
        "noprogress": True,
        "quiet": True,
        "no_warnings": False,
        "ignoreerrors": False,
        "noplaylist": True,
        # Force the "tv" client: YouTube now gates the default/web client's
        # high-quality GVS URLs behind a PO token, returning HTTP 403 on the
        # media download for many videos. The "tv" client serves the same
        # best formats (e.g. AV1 401 + opus 251) with working URLs, no PO token.
        "extractor_args": {"youtube": {"player_client": ["tv"]}},
        "progress_hooks": [_make_progress_hook(q, state, job)],
        "postprocessor_hooks": [_make_pp_hook(q, state, job)],
    }
    if cookies_from_browser:
        base["cookiesfrombrowser"] = (cookies_from_browser,)

    if mode == "full":
        base["format"] = build_full_selector(quality, codec)
        # Container resolution mirrors downloader.download_full:
        #   - explicit container wins
        #   - codec=h264 -> forced mp4
        #   - codec=original -> let yt-dlp pick native (no merge_output_format)
        if container:
            merge_format: str | None = container.lower()
        elif codec.lower() == "h264":
            merge_format = "mp4"
        else:
            merge_format = None
        embed_thumb = merge_format == "mp4"
        base["writethumbnail"] = embed_thumb
        base["postprocessors"] = [{"key": "FFmpegMetadata"}]
        if embed_thumb:
            base["postprocessors"].append({"key": "EmbedThumbnail"})
        if merge_format is not None:
            base["merge_output_format"] = merge_format
    elif mode == "video":
        base["format"] = build_video_only_selector(quality, codec)
        base["postprocessors"] = [{"key": "FFmpegMetadata"}]
    else:
        base["format"] = build_audio_selector(audio_format)
        pp: list[dict[str, Any]] = []
        if audio_format.lower() == "mp3":
            pp.append({
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "320",
            })
        pp.append({"key": "FFmpegMetadata"})
        base["postprocessors"] = pp

    return base


def _final_filepath(info: dict[str, Any] | None) -> str | None:
    """Authoritative post-processing output path from a yt-dlp download result.

    Don't trust the postprocessor hooks for the final path: yt-dlp fires the
    'finished' hook with a snapshot of the info dict taken *before* the
    post-processor ran, so e.g. FFmpegExtractAudio's own event still names the
    pre-conversion file (.webm before mp3 extraction). The result's
    requested_downloads[].filepath is updated to the final file, so it is the
    reliable source — the last entry is the merged/converted output.
    """
    if not info:
        return None
    for d in reversed(info.get("requested_downloads") or []):
        fp = d.get("filepath") or d.get("_filename")
        if fp:
            return fp
    return info.get("filepath")


def _run_download_thread(job: dict[str, Any]) -> None:
    """Run the actual download. Pushes events to job['queue'] until 'done' or 'error'."""
    global _current_job
    q: Queue = job["queue"]
    state: dict[str, Any] = {}
    try:
        ydl_opts = _build_ydl_opts(
            mode=job["mode"],
            url=job["url"],
            quality=job["quality"],
            codec=job["codec"],
            container=job["container"],
            audio_format=job["audio_format"],
            cookies_from_browser=job["cookies_from_browser"],
            q=q,
            state=state,
            job=job,
        )
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(job["url"], download=False)
            _check_cancelled(job)
            title = (info or {}).get("title", "")
            q.put({"type": "metadata", "title": title})
            # tolerate_transient_file_locks: survive an AV/indexer lock on the
            # ffmpeg post-processor's final rename (e.g. .temp.mp3 -> .mp3).
            # download=True returns the result so we can read the authoritative
            # final path (see _final_filepath) rather than the stale hook path.
            with tolerate_transient_file_locks():
                dl_result = ydl.extract_info(job["url"], download=True)

        last_file = _final_filepath(dl_result) or state.get("last_file")
        abs_file = str(Path(last_file).resolve()) if last_file else None
        q.put({
            "type": "done",
            "file": abs_file,
            "title": title,
        })
    except yt_dlp.utils.DownloadCancelled:
        q.put({"type": "cancelled", "message": "Download cancelled by user"})
        logger.info("Job %s cancelled by user", job["id"])
    except yt_dlp.utils.DownloadError as e:
        # yt-dlp wraps the cancel exception in a DownloadError sometimes
        if job.get("cancelled"):
            q.put({"type": "cancelled", "message": "Download cancelled by user"})
            logger.info("Job %s cancelled by user", job["id"])
        else:
            kind, message = _clean_error(e)
            q.put({"type": "error", "kind": kind, "message": message})
            logger.warning("Download error for job %s [%s]: %s", job["id"], kind, message)
            if kind == "stale-ytdlp":
                # 403 self-heal: stage the latest yt-dlp now so a retry (after
                # the daemon re-execs when idle) uses a fresh copy.
                updater.request_refresh_now()
    except Exception as e:  # noqa: BLE001
        kind, message = _clean_error(e)
        q.put({"type": "error", "kind": "unexpected", "message": message})
        logger.exception("Unexpected error for job %s", job["id"])
    finally:
        with _lock:
            if _current_job is not None and _current_job["id"] == job["id"]:
                _current_job = None


def _pick_best_video(formats: list[dict]) -> dict | None:
    """Highest-resolution video-only format (vcodec != none, acodec == none)."""
    candidates = [f for f in formats if f.get("vcodec") not in (None, "none") and f.get("acodec") in (None, "none")]
    if not candidates:
        return None
    return max(candidates, key=lambda f: (f.get("height") or 0, f.get("tbr") or 0))


def _pick_best_audio(formats: list[dict]) -> dict | None:
    """Highest-bitrate audio-only format (acodec != none, vcodec == none)."""
    candidates = [f for f in formats if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")]
    if not candidates:
        return None
    return max(candidates, key=lambda f: (f.get("abr") or 0, f.get("tbr") or 0))


def _short_codec(codec: str | None) -> str:
    """Map yt-dlp codec strings to short labels: avc1.* -> H.264, vp09.* -> VP9, av01.* -> AV1, mp4a.* -> AAC, opus -> Opus."""
    if not codec:
        return "?"
    c = codec.lower()
    if c.startswith("avc1") or c.startswith("h264"):
        return "H.264"
    if c.startswith("vp09") or c == "vp9":
        return "VP9"
    if c.startswith("av01") or c == "av1":
        return "AV1"
    if c.startswith("mp4a") or c == "aac":
        return "AAC"
    if c == "opus":
        return "Opus"
    return c.split(".")[0].upper()


def _merged_ext(video_ext: str, audio_ext: str) -> str:
    """Mirror yt-dlp's merge container heuristic."""
    if video_ext == audio_ext:
        return video_ext
    if video_ext == "mp4" and audio_ext in ("m4a", "mp4"):
        return "mp4"
    if video_ext == "webm" and audio_ext == "webm":
        return "webm"
    return "mkv"


def create_app() -> Flask:
    app = Flask(__name__)

    @app.after_request
    def _add_cors_headers(response):
        # Permissive CORS: server only listens on 127.0.0.1 by default, so accepting
        # any origin is safe and avoids the moz-extension://<random-uuid> matching pain.
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type"
        response.headers["Access-Control-Max-Age"] = "600"
        return response

    @app.route("/download", methods=["OPTIONS"])
    @app.route("/health", methods=["OPTIONS"])
    @app.route("/events/<job_id>", methods=["OPTIONS"])
    @app.route("/jobs/<job_id>/cancel", methods=["OPTIONS"])
    @app.route("/open-folder", methods=["OPTIONS"])
    @app.route("/shutdown", methods=["OPTIONS"])
    @app.route("/probe", methods=["OPTIONS"])
    def _preflight(job_id=None):
        return ("", 204)

    @app.route("/health", methods=["GET"])
    def health():
        from . import __version__
        with _lock:
            busy = _current_job is not None
            current_id = _current_job["id"] if _current_job else None
        return jsonify({
            "ok": True,
            "version": __version__,
            "ytdlp_version": updater.current_version(),
            "busy": busy,
            "current_job": current_id,
        })

    @app.route("/probe", methods=["POST"])
    def probe():
        data = request.get_json(silent=True) or {}
        url = data.get("url")
        if not url:
            return jsonify({"ok": False, "error": "Missing 'url'"}), 400

        ydl_opts: dict[str, Any] = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            # Force the "tv" client: YouTube now gates the default/web client's
        # high-quality GVS URLs behind a PO token, returning HTTP 403 on the
        # media download for many videos. The "tv" client serves the same
        # best formats (e.g. AV1 401 + opus 251) with working URLs, no PO token.
        "extractor_args": {"youtube": {"player_client": ["tv"]}},
        }
        cookies = data.get("cookies_from_browser")
        if cookies:
            ydl_opts["cookiesfrombrowser"] = (cookies,)

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except yt_dlp.utils.DownloadError as e:
            return jsonify({"ok": False, "error": str(e)}), 400
        except Exception as e:  # noqa: BLE001
            return jsonify({"ok": False, "error": f"Probe failed: {e}"}), 500

        formats = (info or {}).get("formats") or []
        if not formats:
            return jsonify({"ok": False, "error": "No formats found"}), 404

        best_v = _pick_best_video(formats)
        best_a = _pick_best_audio(formats)

        if best_v is None or best_a is None:
            return jsonify({"ok": False, "error": "Missing video or audio stream"}), 404

        full = {
            "video_codec": _short_codec(best_v.get("vcodec")),
            "audio_codec": _short_codec(best_a.get("acodec")),
            "video_ext":   best_v.get("ext", "?"),
            "audio_ext":   best_a.get("ext", "?"),
            "merged_ext":  _merged_ext(best_v.get("ext", ""), best_a.get("ext", "")),
        }
        video_only = {
            "video_codec": _short_codec(best_v.get("vcodec")),
            "ext":         best_v.get("ext", "?"),
        }
        audio_only = {
            "audio_codec": _short_codec(best_a.get("acodec")),
            "ext":         best_a.get("ext", "?"),
        }

        return jsonify({
            "ok": True,
            "formats": {
                "full":       full,
                "video_only": video_only,
                "audio_only": audio_only,
            },
        })

    @app.route("/download", methods=["POST"])
    def start_download():
        global _current_job
        data = request.get_json(silent=True) or {}
        url = data.get("url")
        mode = data.get("mode", "full")

        if not url:
            return jsonify({"ok": False, "error": "Missing 'url'"}), 400
        if mode not in VALID_MODES:
            return jsonify({"ok": False, "error": f"Invalid mode '{mode}'. Use full|video|audio."}), 400

        with _lock:
            if _current_job is not None:
                return jsonify({
                    "ok": False,
                    "error": "Another download is already running.",
                    "current_job": _current_job["id"],
                }), 409

            job = {
                "id": uuid.uuid4().hex[:12],
                "url": url,
                "mode": mode,
                "quality": data.get("quality", "best"),
                "codec": data.get("codec", "original"),
                "container": data.get("container"),
                "audio_format": data.get("audio_format", "original"),
                "cookies_from_browser": data.get("cookies_from_browser"),
                "queue": Queue(),
            }
            _current_job = job

        thread = threading.Thread(target=_run_download_thread, args=(job,), daemon=True)
        thread.start()
        return jsonify({"ok": True, "job_id": job["id"]}), 202

    @app.route("/events/<job_id>", methods=["GET"])
    def events(job_id: str):
        with _lock:
            if _current_job is None or _current_job["id"] != job_id:
                return jsonify({"ok": False, "error": "Unknown or finished job"}), 404
            q: Queue = _current_job["queue"]

        def stream() -> Iterator[str]:
            yield "retry: 5000\n\n"
            while True:
                try:
                    event = q.get(timeout=SSE_KEEPALIVE_SECONDS)
                except Empty:
                    yield ": keep-alive\n\n"
                    continue
                yield f"data: {json.dumps(event)}\n\n"
                if event.get("type") in {"done", "error", "cancelled"}:
                    break

        return Response(
            stream_with_context(stream()),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    @app.route("/jobs/<job_id>/cancel", methods=["POST"])
    def cancel_job(job_id: str):
        with _lock:
            if _current_job is None or _current_job["id"] != job_id:
                return jsonify({"ok": False, "error": "Unknown or finished job"}), 404
            _current_job["cancelled"] = True
        return jsonify({"ok": True, "cancelled": True})

    @app.route("/open-folder", methods=["POST"])
    def open_folder():
        data = request.get_json(silent=True) or {}
        path = data.get("path")
        if not path:
            return jsonify({"ok": False, "error": "Missing 'path'"}), 400
        try:
            p = Path(path).resolve()
        except (OSError, ValueError) as e:
            return jsonify({"ok": False, "error": f"Invalid path: {e}"}), 400

        folder = p.parent if p.is_file() else p
        if not folder.exists():
            return jsonify({
                "ok": False,
                "error": "Folder does not exist",
                "folder": str(folder),
            }), 404

        try:
            system = platform.system()
            if system == "Windows":
                os.startfile(str(folder))  # noqa: S606
            elif system == "Darwin":
                args = ["open"]
                if p.is_file():
                    args.append("-R")
                args.append(str(p))
                subprocess.Popen(args)
            else:
                subprocess.Popen(["xdg-open", str(folder)])
        except Exception as e:  # noqa: BLE001
            logger.exception("Failed to open folder %s", path)
            return jsonify({"ok": False, "error": str(e), "folder": str(folder)}), 500

        return jsonify({"ok": True, "folder": str(folder)})

    @app.route("/shutdown", methods=["POST"])
    def shutdown():
        # Schedule a hard exit after the response is flushed. Used by stop_server.bat.
        threading.Timer(0.2, lambda: os._exit(0)).start()
        logger.info("Shutdown requested")
        return jsonify({"ok": True, "shutting_down": True})

    return app


def run_server(host: str = "127.0.0.1", port: int = 7531) -> None:
    """Run the Flask app in single-process, threaded mode."""
    app = create_app()
    # Keep yt-dlp fresh at runtime so YouTube's periodic changes don't break
    # downloads with 403s. Background-only; re-execs to apply (frozen) when idle.
    updater.start_background_refresh(is_busy=get_busy)
    app.run(host=host, port=port, threaded=True, use_reloader=False)

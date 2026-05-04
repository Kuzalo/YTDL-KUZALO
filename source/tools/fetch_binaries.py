"""Download ffmpeg.exe / ffprobe.exe / deno.exe into third_party/bin/.

Idempotent: skips files that already exist. Run once before the first build.

Sources:
  - ffmpeg : https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip
            (official "essentials" build maintained by Gyan Doshi, redirects to
            a versioned GitHub release zip)
  - deno   : https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip
            (stable redirect to the latest Windows x64 build)

Both archives are extracted in-memory; we only keep the .exe files we need.
"""

from __future__ import annotations

import hashlib
import io
import sys
import urllib.request
import zipfile
from pathlib import Path

FFMPEG_URL = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
DENO_URL = "https://github.com/denoland/deno/releases/latest/download/deno-x86_64-pc-windows-msvc.zip"


def _download(url: str) -> bytes:
    print(f"  GET {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "ytdl-kuzalo-build"})
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
        data = resp.read()
    sha = hashlib.sha256(data).hexdigest()[:16]
    print(f"      -> {len(data):,} bytes, sha256 prefix: {sha}")
    return data


def _extract_member(zip_bytes: bytes, member_suffix: str, dest: Path) -> None:
    """Extract the FIRST entry whose path ends with member_suffix."""
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as z:
        match = None
        for name in z.namelist():
            if name.endswith(member_suffix):
                match = name
                break
        if match is None:
            raise RuntimeError(f"No entry ending with {member_suffix!r} in archive")
        with z.open(match) as src, dest.open("wb") as out:
            out.write(src.read())
    print(f"      -> {dest} ({dest.stat().st_size:,} bytes)")


def fetch_ffmpeg(bin_dir: Path) -> None:
    needed = {"ffmpeg.exe", "ffprobe.exe"}
    have = {p.name for p in bin_dir.glob("*.exe")} & needed
    if have == needed:
        print("[skip] ffmpeg + ffprobe already present")
        return
    print("[fetch] ffmpeg essentials build")
    blob = _download(FFMPEG_URL)
    for exe in ("ffmpeg.exe", "ffprobe.exe"):
        _extract_member(blob, f"/bin/{exe}", bin_dir / exe)


def fetch_deno(bin_dir: Path) -> None:
    target = bin_dir / "deno.exe"
    if target.exists():
        print("[skip] deno already present")
        return
    print("[fetch] deno (latest)")
    blob = _download(DENO_URL)
    _extract_member(blob, "deno.exe", target)


def main() -> int:
    project = Path(__file__).resolve().parent.parent
    bin_dir = project / "third_party" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)

    try:
        fetch_ffmpeg(bin_dir)
        fetch_deno(bin_dir)
    except Exception as e:  # noqa: BLE001
        print(f"\n[ERR] Fetch failed: {e}", file=sys.stderr)
        print("\nIf the network is blocked, download manually and place in:", file=sys.stderr)
        print(f"  {bin_dir}", file=sys.stderr)
        print("Files needed: ffmpeg.exe, ffprobe.exe, deno.exe", file=sys.stderr)
        return 1

    print("\nBundled binaries ready:")
    for p in sorted(bin_dir.glob("*.exe")):
        print(f"  {p.name:14}  {p.stat().st_size:>14,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())

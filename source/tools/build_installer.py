"""End-to-end installer build for YTDL-Kuzalo (Windows-only).

Pipeline:
  1. Verify build deps (PyInstaller, Pillow, ISCC.exe)
  2. Build assets/logo.ico (idempotent)
  3. Fetch ffmpeg / ffprobe / deno into third_party/bin/ (idempotent)
  4. Resolve the Firefox .xpi to ship: prefer a signed copy if present
  5. Run PyInstaller → dist/ytdl-kuzalo/
  6. Run ISCC.exe → installer/YTDL-KuzaloSetup.exe
  7. Copy the final .exe to the project root

Usage:
    python tools/build_installer.py
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


# ---------------------------------------------------------- helpers

def step(msg: str) -> None:
    print(f"\n=== {msg} ===")


def run(cmd: list[str], **kw) -> None:
    print(f"  $ {' '.join(str(c) for c in cmd)}")
    subprocess.run(cmd, check=True, **kw)


def find_iscc() -> Path:
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Inno Setup 6" / "ISCC.exe",
    ]
    for c in candidates:
        if c.is_file():
            return c
    found = shutil.which("ISCC.exe") or shutil.which("ISCC")
    if found:
        return Path(found)
    raise SystemExit(
        "ISCC.exe not found. Install with:  winget install --id JRSoftware.InnoSetup"
    )


def check_build_deps() -> Path:
    step("Checking build dependencies")
    try:
        import PyInstaller  # noqa: F401
        print("  [OK] PyInstaller")
    except ImportError as e:
        raise SystemExit(
            "PyInstaller missing. Run:  python -m pip install pyinstaller"
        ) from e
    try:
        import PIL  # noqa: F401
        print("  [OK] Pillow")
    except ImportError as e:
        raise SystemExit("Pillow missing. Run:  python -m pip install pillow") from e
    iscc = find_iscc()
    print(f"  [OK] ISCC.exe ({iscc})")
    return iscc


# ---------------------------------------------------------- assets

def build_assets() -> None:
    step("Building assets/logo.ico")
    ico = PROJECT / "assets" / "logo.ico"
    if ico.is_file():
        print(f"  [skip] {ico} already exists")
        return
    run([sys.executable, str(PROJECT / "tools" / "build_assets.py")])


def fetch_binaries() -> None:
    step("Fetching ffmpeg / ffprobe / deno")
    bin_dir = PROJECT / "third_party" / "bin"
    needed = {"ffmpeg.exe", "ffprobe.exe", "deno.exe"}
    have = {p.name for p in bin_dir.glob("*.exe")} if bin_dir.is_dir() else set()
    if needed.issubset(have):
        print(f"  [skip] all 3 already in {bin_dir}")
        return
    run([sys.executable, str(PROJECT / "tools" / "fetch_binaries.py")])


# ---------------------------------------------------------- extension

def resolve_extension_xpi() -> Path:
    """Pick the best .xpi to ship.

    Priority:
      1. dist/ytdl-kuzalo.xpi  (already-stable file, e.g. previous build's output)
      2. *signed*.xpi at project root (the AMO-signed file the user downloaded)
      3. dist/ytdl-kuzalo-<version>.xpi (last unsigned build)
      4. Otherwise rebuild an unsigned one via tools/build_xpi.py

    Returns the path of the file finally placed at dist/ytdl-kuzalo.xpi.
    """
    step("Resolving Firefox extension .xpi")
    dist = PROJECT / "dist"
    dist.mkdir(exist_ok=True)
    target = dist / "ytdl-kuzalo.xpi"

    # Look for an AMO-signed XPI in the conventional locations:
    #   - <project>/installer/*signed*.xpi  (committed in the repo)
    #   - <project>/*signed*.xpi            (dropped at the project root)
    #   - <project>/../*signed*.xpi         (one level up — when source/ lives in a repo)
    search_dirs = [PROJECT / "installer", PROJECT, PROJECT.parent]
    signed_candidates: list[Path] = []
    for d in search_dirs:
        if d.is_dir():
            signed_candidates.extend(sorted(d.glob("*signed*.xpi")))
            signed_candidates.extend(sorted(d.glob("*Signed*.xpi")))
    if signed_candidates:
        src = signed_candidates[-1]  # newest by name
        print(f"  using signed XPI: {src.name}")
        if target.exists():
            target.unlink()
        shutil.copy2(src, target)
        return target

    # 3) Latest unsigned versioned build
    unsigned = sorted(dist.glob("ytdl-kuzalo-*.xpi"))
    if unsigned:
        src = unsigned[-1]
        print(f"  using unsigned XPI: {src.name} (will not install in stable Firefox without dev mode)")
        if target.exists():
            target.unlink()
        shutil.copy2(src, target)
        return target

    # 4) Build a new unsigned one
    print("  no XPI found — building unsigned via tools/build_xpi.py")
    run([sys.executable, str(PROJECT / "tools" / "build_xpi.py")])
    unsigned = sorted(dist.glob("ytdl-kuzalo-*.xpi"))
    if not unsigned:
        raise SystemExit("Build XPI step did not produce any .xpi")
    src = unsigned[-1]
    if target.exists():
        target.unlink()
    shutil.copy2(src, target)
    return target


# ---------------------------------------------------------- pyinstaller + inno

def run_pyinstaller() -> None:
    step("Running PyInstaller")
    # Wipe stale build/ + dist/ytdl-kuzalo/ to avoid cached artifacts.
    for stale in (PROJECT / "build", PROJECT / "dist" / "ytdl-kuzalo"):
        if stale.exists():
            shutil.rmtree(stale)
    run(
        [sys.executable, "-m", "PyInstaller", "ytdl-kuzalo.spec", "--noconfirm"],
        cwd=str(PROJECT),
    )
    out = PROJECT / "dist" / "ytdl-kuzalo"
    if not out.is_dir():
        raise SystemExit(f"Expected PyInstaller output at {out}, not found.")
    print(f"  [OK] {out}")


def run_iscc(iscc: Path) -> Path:
    step("Compiling Inno Setup script")
    iss = PROJECT / "installer" / "YTDL-KuzaloSetup.iss"
    run([str(iscc), str(iss)])
    out = PROJECT / "installer" / "YTDL-KuzaloSetup.exe"
    if not out.is_file():
        raise SystemExit(f"Expected installer at {out}, not found.")
    print(f"  [OK] {out} ({out.stat().st_size:,} bytes)")
    return out


def stage_release(installer: Path) -> Path:
    """Copy the built installer where end users expect to find it.

    Layout-aware:
      - If PROJECT is named 'source/' (the GitHub-publish layout), stage one
        level up so the .exe sits at the repo root next to README.md.
      - Otherwise stage in PROJECT (the dev workspace layout).
    """
    step("Staging installer")
    if PROJECT.name == "source" and (PROJECT.parent / "README.md").is_file():
        dst_dir = PROJECT.parent
    else:
        dst_dir = PROJECT
    dst = dst_dir / installer.name
    if dst.exists():
        dst.unlink()
    shutil.copy2(installer, dst)
    print(f"  -> {dst}")
    return dst


# ---------------------------------------------------------- main

def main() -> int:
    if sys.platform != "win32":
        print("This installer build is Windows-only.", file=sys.stderr)
        return 1

    iscc = check_build_deps()
    build_assets()
    fetch_binaries()
    resolve_extension_xpi()
    run_pyinstaller()
    installer = run_iscc(iscc)
    final = stage_release(installer)

    print()
    print("=" * 60)
    print(f"  YTDL-KuzaloSetup.exe ready at:")
    print(f"    {final}")
    print(f"    ({final.stat().st_size:,} bytes)")
    print("=" * 60)
    return 0


if __name__ == "__main__":
    sys.exit(main())

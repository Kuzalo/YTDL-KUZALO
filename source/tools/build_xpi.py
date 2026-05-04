"""Build a Firefox extension .xpi from the extension/ folder.

Produces a ZIP with forward-slash paths (POSIX) so Mozilla's signing
validator never complains about path separators.

Usage:
    python tools/build_xpi.py
"""

from __future__ import annotations

import json
import os
import sys
import zipfile
from pathlib import Path


def main() -> int:
    project = Path(__file__).resolve().parent.parent
    src = project / "extension"
    if not src.is_dir():
        print(f"[ERR] {src} not found", file=sys.stderr)
        return 1

    manifest = json.loads((src / "manifest.json").read_text(encoding="utf-8"))
    name = manifest["name"].lower().replace(" ", "-")
    version = manifest["version"]

    dist = project / "dist"
    dist.mkdir(exist_ok=True)
    out = dist / f"{name}-{version}.xpi"
    if out.exists():
        out.unlink()

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for root, _dirs, files in os.walk(src):
            for f in sorted(files):
                full = Path(root) / f
                rel = full.relative_to(src).as_posix()  # forward slashes
                zf.write(full, rel)

    size = out.stat().st_size
    print(f"Built {out}")
    print(f"  size    : {size:,} bytes")
    print(f"  version : {version}")
    print(f"  entries :")
    with zipfile.ZipFile(out) as zf:
        for n in zf.namelist():
            print(f"    {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

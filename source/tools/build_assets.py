"""Generate assets/logo.ico from the largest extension icon.

Run once after dropping a new icon-128.png in extension/icons/.
"""

from __future__ import annotations

import sys
from pathlib import Path


def main() -> int:
    project = Path(__file__).resolve().parent.parent
    src_png = project / "extension" / "icons" / "icon-128.png"
    out_ico = project / "assets" / "logo.ico"

    if not src_png.is_file():
        print(f"[ERR] Source icon missing: {src_png}", file=sys.stderr)
        return 1

    try:
        from PIL import Image
    except ImportError:
        print("[ERR] Pillow not installed. Run: python -m pip install pillow", file=sys.stderr)
        return 1

    img = Image.open(src_png).convert("RGBA")

    # Square-pad if needed (.ico requires square frames).
    if img.size[0] != img.size[1]:
        side = max(img.size)
        canvas = Image.new("RGBA", (side, side), (0, 0, 0, 0))
        canvas.paste(img, ((side - img.size[0]) // 2, (side - img.size[1]) // 2), img)
        img = canvas

    out_ico.parent.mkdir(parents=True, exist_ok=True)
    sizes = [(s, s) for s in (16, 24, 32, 48, 64, 128, 256)]
    img.save(out_ico, format="ICO", sizes=sizes)
    print(f"Built {out_ico}")
    print(f"  sizes: {[s[0] for s in sizes]}")
    print(f"  size : {out_ico.stat().st_size:,} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())

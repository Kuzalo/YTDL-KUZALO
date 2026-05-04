"""Generate the three PNG icons used by the Firefox extension.

Run from the project root:
    python tools/make_icons.py

Icons are written to extension/icons/icon-{16,48,128}.png. Re-run to regenerate.
"""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw

ICON_SIZES = (16, 48, 128)
BG_COLOR = (220, 50, 47, 255)   # YouTube-ish red
FG_COLOR = (255, 255, 255, 255)


def make_icon(size: int, output_path: Path) -> None:
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    radius = max(2, size // 5)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=BG_COLOR)

    cx = size / 2
    top_margin = size * 0.22
    shaft_w = max(2, size // 6)
    shaft_h = size * 0.30
    head_w = size * 0.55
    head_h = size * 0.22
    line_y = size - max(3, size * 0.16)
    line_w = size * 0.55
    line_h = max(2, size // 14)

    d.rectangle(
        [cx - shaft_w / 2, top_margin, cx + shaft_w / 2, top_margin + shaft_h],
        fill=FG_COLOR,
    )

    d.polygon(
        [
            (cx - head_w / 2, top_margin + shaft_h),
            (cx + head_w / 2, top_margin + shaft_h),
            (cx, top_margin + shaft_h + head_h),
        ],
        fill=FG_COLOR,
    )

    d.rectangle(
        [cx - line_w / 2, line_y, cx + line_w / 2, line_y + line_h],
        fill=FG_COLOR,
    )

    img.save(output_path, "PNG")


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    out_dir = root / "extension" / "icons"
    out_dir.mkdir(parents=True, exist_ok=True)
    for size in ICON_SIZES:
        path = out_dir / f"icon-{size}.png"
        make_icon(size, path)
        print(f"wrote {path}")


if __name__ == "__main__":
    main()

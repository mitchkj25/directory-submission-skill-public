"""Resize a provided logo or screenshot to a directory's dimension limit.

The output keeps the original aspect ratio and never enlarges the image.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image


def fit_image(source: Path, destination: Path, max_width: int, max_height: int) -> tuple[int, int]:
    if max_width < 1 or max_height < 1:
        raise ValueError("max width and max height must be at least 1")
    with Image.open(source) as image:
        image = image.convert("RGBA") if image.mode in {"P", "LA"} else image.copy()
        image.thumbnail((max_width, max_height))
        destination.parent.mkdir(parents=True, exist_ok=True)
        suffix = destination.suffix.lower()
        if suffix in {".jpg", ".jpeg"} and image.mode == "RGBA":
            image = image.convert("RGB")
        image.save(destination)
        return image.size


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fit a logo or screenshot inside a maximum width and height.")
    parser.add_argument("source")
    parser.add_argument("--out", required=True)
    parser.add_argument("--max-width", type=int, required=True)
    parser.add_argument("--max-height", type=int, required=True)
    args = parser.parse_args(argv)
    width, height = fit_image(Path(args.source), Path(args.out), args.max_width, args.max_height)
    print(f"Wrote {args.out} ({width}x{height})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

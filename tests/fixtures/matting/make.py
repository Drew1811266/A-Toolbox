"""Composite a known RGBA foreground for cutout tests. Only Pillow is needed."""

import argparse
import math
import random
from pathlib import Path

from PIL import Image


def composite(source, stem, textured=False):
    with Image.open(source) as original:
        rgba = original.convert("RGBA")
    if rgba.getchannel("A").getextrema() != (0, 255):
        raise ValueError("Supply a cutout with transparent and opaque pixels.")
    rgba.thumbnail((640, 512), Image.Resampling.LANCZOS)
    alpha = rgba.getchannel("A")
    w, h = rgba.size
    rng = random.Random(20261205)
    background = Image.new("RGB", (w, h))
    colors = []
    for y in range(h):
        for x in range(w):
            grain = rng.randrange(-2, 3)
            if textured:
                wave = 9 * math.sin(x / 12 + math.sin(y / 82)) + 5 * math.sin(
                    x / 3 + y / 65
                )
                seam = -26 if (x + y // 20) % 91 < 3 else 0
                shade = int(wave + seam + grain)
                colors.append((139 + shade, 120 + shade, 99 + shade))
            else:
                shade = int(29 * y / h + 11 * x / w) + grain
                colors.append((228 - shade, 220 - shade, 203 - shade))
    background.putdata(colors)
    background.paste(rgba.convert("RGB"), mask=alpha)
    stem.parent.mkdir(parents=True, exist_ok=True)
    background.save(stem.with_suffix(".jpg"), quality=95, subsampling=0)
    alpha.save(stem.with_name(stem.name + "-alpha.png"), optimize=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output_stem", type=Path)
    parser.add_argument("--textured", action="store_true")
    args = parser.parse_args()
    composite(args.source, args.output_stem, args.textured)

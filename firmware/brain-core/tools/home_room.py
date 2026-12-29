"""Makes main/home/room.bin, the still picture of her room the new look is painted over.

    python tools/home_room.py <picture of the room, square> main/home/room.bin

The file: 256 colours of three bytes (red, green, blue), then 240 x 240 bytes, a colour each, one
row after another. Needs Pillow; run by hand when the design's room changes, never by the build."""
from __future__ import annotations

import sys

from PIL import Image

SIDE = 240


def main() -> None:
    picture, out = sys.argv[1:]
    room = Image.open(picture).convert("RGB").resize((SIDE, SIDE), Image.LANCZOS)
    small = room.quantize(256, method=Image.Quantize.MEDIANCUT, kmeans=8, dither=Image.Dither.FLOYDSTEINBERG)
    colours = bytes(small.getpalette())[:768].ljust(768, b"\0")
    with open(out, "wb") as f:
        f.write(colours + small.tobytes())


if __name__ == "__main__":
    main()

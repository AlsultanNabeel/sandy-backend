"""What the repository itself must not carry: hidden marks in its images, a hook that tells how to
get around it."""
from __future__ import annotations

import struct
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# What a picture needs to be drawn right. Anything else is a note about it: who made it, with what.
DRAWN_WITH = {"IHDR", "PLTE", "tRNS", "cHRM", "gAMA", "iCCP", "sBIT", "sRGB", "cICP", "bKGD", "pHYs",
              "IDAT", "IEND"}


def _chunks(data: bytes) -> set[str]:
    at, seen = 8, set()
    while at < len(data):
        size, = struct.unpack(">I", data[at:at + 4])
        seen.add(data[at + 4:at + 8].decode("ascii"))
        at += 12 + size
    return seen


def test_the_images_carry_nothing_but_the_picture():
    listed = subprocess.run(["git", "ls-files", "-z", "*.png"], cwd=ROOT, capture_output=True,
                            text=True, check=True).stdout
    images = [ROOT / name for name in listed.split("\0") if name]
    assert images
    extra = {p.name: _chunks(p.read_bytes()) - DRAWN_WITH for p in images}
    assert not {name: marks for name, marks in extra.items() if marks}


def test_the_push_hook_never_says_how_to_skip_it():
    assert "no-verify" not in (ROOT / ".githooks/pre-push").read_text(encoding="utf-8")

"""Numbers on the robot's screen read in the right order (16 Dec 2026).

LVGL 8.3 takes the Arabic-Indic digits (U+0660..U+0669, U+06F0..U+06F9) for right-to-left
letters, so «١٠:٣٠» came out as «٠٣:٠١» and a pill count on a reminder was backwards. The
board writes them as 0-9 before it draws them, which LVGL keeps left to right inside Arabic
text. These tests compile the firmware's own file with the host's C compiler and call it.
"""

from __future__ import annotations

import ctypes
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "firmware" / "brain-core" / "main"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    if not CC:
        pytest.skip("no C compiler on this machine")
    out = tmp_path_factory.mktemp("screen_text") / "libscreentext.so"
    subprocess.run(
        [CC, "-std=c11", "-O1", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
         "-I", str(MAIN / "include"), str(MAIN / "sandy_screen_text.c"), "-o", str(out)],
        check=True, capture_output=True, text=True,
    )
    lib = ctypes.CDLL(str(out))
    lib.screen_text_western_digits.argtypes = [ctypes.c_char_p]
    lib.screen_text_western_digits.restype = None
    return lib


def _fix(lib, text: str) -> str:
    buf = ctypes.create_string_buffer(text.encode("utf-8"), 256)
    lib.screen_text_western_digits(buf)
    return buf.value.decode("utf-8")


@pytest.mark.parametrize(("shown", "drawn"), [
    ("١٠:٣٠ الصبح", "10:30 الصبح"),
    ("خذ ٢ حبة", "خذ 2 حبة"),
    ("۱۲۳۴۵۶۷۸۹۰", "1234567890"),   # the Persian digits too
    ("Take 2 pills", "Take 2 pills"),
    ("بدون أرقام", "بدون أرقام"),
    ("", ""),
])
def test_arabic_indic_digits_are_drawn_as_0_to_9(lib, shown, drawn):
    assert _fix(lib, shown) == drawn


def _body(src: str, sig: str) -> str:
    body = src[src.index(sig):]
    return body[:body.index("\n}\n")]


def test_every_text_the_screen_draws_goes_through_it():
    src = (MAIN / "sandy_screen.c").read_text(encoding="utf-8")
    assert "screen_text_western_digits(s_text)" in _body(src, "void screen_show_text(")
    # A card's fields and a note's text and time are all read with card_copy.
    assert "screen_text_western_digits(dst)" in _body(src, "static void card_copy(")


def test_the_build_lists_the_file():
    cmake = (MAIN / "CMakeLists.txt").read_text(encoding="utf-8")
    assert '"sandy_screen_text.c"' in cmake

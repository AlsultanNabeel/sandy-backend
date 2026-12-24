"""Every text on her screen shows whole (0.13.18, 16 Dec 2026).

The pill above her brows cut a long line with dots (the date, «Wednesday 16 December», did not
fit), so did what he focuses on, and the panel's lines and cards cut a text too long for their
font. Now the pill and the focus line go on to a second line, and the panel draws a text too
long for its font in a smaller one; dots only if even the smallest cannot hold it. These checks
read the sources.
"""

from __future__ import annotations

from pathlib import Path

from firmware_source import face_source

MAIN = Path(__file__).resolve().parent.parent / "firmware" / "brain-core" / "main"


def _src(name: str) -> str:
    return (MAIN / name).read_text(encoding="utf-8")


def _between(src: str, start: str, end: str) -> str:
    i = src.index(start)
    return src[i:src.index(end, i)]


def test_the_pill_and_the_focus_line_wrap_instead_of_cutting():
    face = face_source()
    assert "lv_label_set_long_mode(s_busy, LV_LABEL_LONG_WRAP)" in face
    assert "lv_label_set_long_mode(s_focus_label, LV_LABEL_LONG_WRAP)" in face
    assert "LV_LABEL_LONG_DOT" not in face


def test_the_panel_tries_a_smaller_font_before_dots():
    screen = _src("sandy_screen.c")
    put = _between(screen, "static int label_put(", "\n}\n")
    assert "font_smallest()" in put and put.index("font_smallest()") < put.index("LV_LABEL_LONG_DOT")
    card = _between(screen, "static void card_put(", "\n}\n")
    assert "font_fitting(" in card

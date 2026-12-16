"""Text the robot puts on its own screen uses only characters its fonts have.

The Arabic fonts (`sandy_font_ar_24/32`) hold printable ASCII, the Arabic
block and its presentation forms. Any other character, such as the single
ellipsis character, is drawn as an empty box. Literals passed to
`screen_show_text` and `lv_label_set_text` are checked here.
"""
import pathlib
import re

import pytest

MAIN = pathlib.Path(__file__).resolve().parents[1] / "firmware" / "brain-core" / "main"
CALL = re.compile(r'\b(?:screen_show_text|lv_label_set_text)\([^;]*?"((?:[^"\\]|\\.)*)"')


def _in_font(ch):
    c = ord(ch)
    return 0x20 <= c <= 0x7E or 0x600 <= c <= 0x6FF or 0xFE70 <= c <= 0xFEFF


def _literals():
    for path in sorted(MAIN.glob("*.c")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for text in CALL.findall(line):
                yield f"{path.name}:{n}", text


def test_some_literals_found():
    assert any(True for _ in _literals())


@pytest.mark.parametrize("where,text", list(_literals()))
def test_screen_literal_in_font(where, text):
    bad = [ch for ch in text if not _in_font(ch)]
    assert not bad, f"{where}: {text!r} has {bad!r}, which the font draws as a box"

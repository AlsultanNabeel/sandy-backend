"""Times, dates, percentages and phone numbers beside Arabic on the robot's screen (29 Dec 2026).

LVGL 8.3 keeps digits in their order inside a line that runs right to left, but not the signs
between them: «دوا الضغط 7:45» was drawn as 45:7. `sandy_screen_bidi.c` stands over LVGL's own
layout of a line; here LVGL's file itself (pinned, fetched by CI) runs with it and without it.

A line is written below as it is drawn, from left to right: Arabic letters come last to first.
"""
from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BRAIN = ROOT / "firmware/brain-core"
MAIN = BRAIN / "main"
LVGL = BRAIN / "managed_components/lvgl__lvgl/src/misc/lv_bidi.c"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
LTR, RTL, AUTO = 0, 1, 2

# What lv_bidi.c takes from the rest of LVGL.
LVGL_H = """
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#define LV_USE_BIDI 1
enum { LV_BASE_DIR_LTR, LV_BASE_DIR_RTL, LV_BASE_DIR_AUTO, LV_BASE_DIR_NEUTRAL = 0x20, LV_BASE_DIR_WEAK };
#define LV_BIDI_BASE_DIR_DEF LV_BASE_DIR_AUTO
typedef uint8_t lv_base_dir_t;
typedef uint8_t lv_text_align_t;
enum { LV_TEXT_ALIGN_AUTO, LV_TEXT_ALIGN_LEFT, LV_TEXT_ALIGN_CENTER, LV_TEXT_ALIGN_RIGHT };
#define lv_mem_alloc malloc
#define lv_mem_free free
#define lv_mem_buf_get malloc
#define lv_mem_buf_release free
#define lv_memcpy memcpy
static inline uint8_t _lv_txt_encoded_size(const char *s) {
    const uint8_t c = (uint8_t)*s;
    return c < 0x80 ? 1 : (c & 0xE0) == 0xC0 ? 2 : (c & 0xF0) == 0xE0 ? 3 : 4;
}
static inline uint32_t _lv_txt_encoded_next(const char *t, uint32_t *i) {
    uint32_t at = i ? *i : 0;
    const int n = _lv_txt_encoded_size(&t[at]);
    uint32_t c = n == 1 ? (uint8_t)t[at] : (uint8_t)t[at] & (0xFF >> (n + 1));
    for (int k = 1; k < n; k++) c = c << 6 | ((uint8_t)t[at + k] & 0x3F);
    if (i) *i = at + n;
    return c;
}
static inline uint32_t _lv_txt_encoded_prev(const char *t, uint32_t *i) {
    do (*i)--; while (((uint8_t)t[*i] & 0xC0) == 0x80);
    uint32_t at = *i;
    return _lv_txt_encoded_next(t, &at);
}
lv_base_dir_t _lv_bidi_detect_base_dir(const char *txt);
void lv_bidi_calculate_align(lv_text_align_t *align, lv_base_dir_t *base_dir, const char *txt);
void _lv_bidi_process(const char *in, char *out, lv_base_dir_t base);
uint16_t _lv_bidi_get_logical_pos(const char *, char **, uint32_t, lv_base_dir_t, uint32_t, bool *);
uint16_t _lv_bidi_get_visual_pos(const char *, char **, uint16_t, lv_base_dir_t, uint32_t, bool *);
void _lv_bidi_process_paragraph(const char *in, char *out, uint32_t len, lv_base_dir_t base,
                                uint16_t *order, uint16_t letters);
"""
CALLER = """
#include "lvgl.h"
void draw(const char *in, char *out, int base, uint16_t *order, int letters) {
    _lv_bidi_process_paragraph(in, out, (uint32_t)strlen(in), (lv_base_dir_t)base, order, (uint16_t)letters);
}
"""


def _build(d: Path, over: bool) -> ctypes.CDLL:
    for name in ("lv_bidi.h", "lv_txt.h", "lvgl.h"):
        (d / name).write_text(LVGL_H if name == "lvgl.h" else '#include "lvgl.h"\n', encoding="utf-8")
    (d / "misc").mkdir(exist_ok=True)
    (d / "misc/lv_mem.h").write_text("", encoding="utf-8")
    shutil.copy(LVGL, d / "misc/lv_bidi.c")
    (d / "misc/lv_bidi.h").write_text('#include "../lvgl.h"\n', encoding="utf-8")
    (d / "misc/lv_txt.h").write_text("", encoding="utf-8")
    (d / "caller.c").write_text(CALLER, encoding="utf-8")
    ours = [str(MAIN / "sandy_screen_bidi.c"), "-Wl,--wrap=_lv_bidi_process_paragraph"] if over else []
    out = d / f"bidi{int(over)}.so"
    done = subprocess.run([CC, "-std=gnu17", "-O1", "-Wall", "-shared", "-fPIC", f"-I{d}",
                           str(d / "caller.c"), str(d / "misc/lv_bidi.c"), *ours, "-o", str(out)],
                          capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    lib = ctypes.CDLL(str(out))
    lib.draw.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.POINTER(ctypes.c_uint16), ctypes.c_int]
    lib._lv_bidi_detect_base_dir.argtypes = [ctypes.c_char_p]
    return lib


@pytest.fixture(scope="module")
def libs(tmp_path_factory):
    if not CC or not LVGL.exists():
        # In CI both are there (tests.yml fetches the file): without them this goes unchecked.
        assert not os.getenv("CI"), "CI has no C compiler or no lv_bidi.c for this test"
        pytest.skip("needs a C compiler and the firmware's components (one firmware build)")
    d = tmp_path_factory.mktemp("bidi")
    return _build(d, False), _build(d, True)


def drawn(lib, text: str, base: int = AUTO) -> str:
    raw = text.encode()
    out = ctypes.create_string_buffer(len(raw) + 1)
    if base == AUTO:
        base = lib._lv_bidi_detect_base_dir(raw)
    lib.draw(raw, out, base, None, 0)
    return out.value.decode()


def rtl(text: str) -> str:
    """Arabic words as they are drawn, from the left."""
    return text[::-1]


NUMBERS = ["7:45", "12:30:05", "29/12", "29/12/2026", "2026-12-29", "50%", "3.5%", "10-12", "10:30-11:45",
           "010-1234-5678", "010 1234 5678", "0599 12 34 56", "20$", "1,250.50", "7"]


@pytest.mark.parametrize("number", NUMBERS)
def test_a_number_beside_arabic_reads_as_it_is_written(libs, number):
    _plain, ours = libs
    assert drawn(ours, f"دوا الضغط {number}") == f"{number} " + rtl("دوا الضغط")
    assert drawn(ours, f"{number} دوا الضغط") == rtl("دوا الضغط") + f" {number}"
    assert drawn(ours, f"موعد {number} بكرا") == rtl("بكرا") + f" {number} " + rtl("موعد")
    assert drawn(ours, f"({number}) موعد") == rtl("موعد") + f" ({number})"
    assert drawn(ours, number, RTL) == number                # alone on a line of an Arabic text


def test_lvgl_alone_turns_them_around(libs):
    """So the part over it can go, the day LVGL is one that keeps them."""
    plain, _ours = libs
    assert drawn(plain, "دوا 7:45") == "45:7 " + rtl("دوا")
    assert drawn(plain, "وصل 50%") == "%50 " + rtl("وصل")


def test_numbers_apart_stay_apart_and_run_with_the_line(libs):
    _plain, ours = libs
    assert drawn(ours, "من 7:45 لـ 8:30") == "8:30 " + rtl("لـ") + " 7:45 " + rtl("من")
    assert drawn(ours, "جرعة 10 20 30") == "30 20 10 " + rtl("جرعة")


@pytest.mark.parametrize("text", [
    "دوا الضغط", "خذ 2 حبة", "Meeting at 7:45", "Pay 50% by 29/12", "شو في اليوم؟", "أحمد: وينك", "", "7:45",
    "+20 100 123 4567", "https://example.org/a-1/b:2", "قال (لا) - ومشي", "فتح WhatsApp 7", "a/b - c:d", "...", "%"])
def test_every_other_text_is_drawn_as_lvgl_has_it(libs, text):
    plain, ours = libs
    for base in (AUTO, LTR, RTL) if text not in ("7:45", "Pay 50% by 29/12", "Meeting at 7:45") else (AUTO, LTR):
        assert drawn(ours, text, base) == drawn(plain, text, base)


def test_in_an_english_line_too(libs):
    _plain, ours = libs
    assert drawn(ours, "Call أحمد 7:45 now") == "Call 7:45 " + rtl("أحمد") + " now"


def test_which_letter_stands_where_is_still_told(libs):
    _plain, ours = libs
    text = "دوا 7:45"
    order = (ctypes.c_uint16 * len(text))()
    out = ctypes.create_string_buffer(len(text.encode()) + 1)
    ours.draw(text.encode(), out, RTL, order, len(text))
    assert "".join(text[k & 0x7FFF] for k in order) == out.value.decode() == "7:45 " + rtl("دوا")


def test_the_build_puts_it_over_lvgl():
    cmake = (MAIN / "CMakeLists.txt").read_text(encoding="utf-8")
    assert '"sandy_screen_bidi.c"' in cmake and '"-Wl,--wrap=_lv_bidi_process_paragraph"' in cmake
    # LVGL comes before main in the link: unasked for, the file is left out and it fails.
    assert '"-u __wrap__lv_bidi_process_paragraph"' in cmake

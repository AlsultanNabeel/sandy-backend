"""Her face shows what she is busy with (0.13.14, 16 Dec 2026).

The server sends `<id>/busy` with `{"lines":[...]}` (`features/robot_busy`): the
radio playing on her, the browser working, background jobs. The board says it draws it
(`screen_busy`), keeps at most three lines, shows one at a time in a dark pill with a cyan rim
above her brows, turning to the next every few seconds, and takes the pill away on an empty
list. A focus session's label owns that line while it shows; a card, a note or a picture covers
it. These checks read the sources.
"""

from __future__ import annotations

import re
from pathlib import Path

from firmware_source import face_source

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "firmware" / "brain-core" / "main"


def _src(name: str) -> str:
    return (MAIN / name).read_text(encoding="utf-8")


def _fn(src: str, sig: str) -> str:
    start = src.index(sig)
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i:j + 1]
    raise AssertionError(f"unbalanced braces after {sig}")


def test_the_board_says_it_draws_the_busy_line_and_routes_it():
    commands = _src("sandy_commands.c")
    caps = re.search(r'#define FACE_CAPS "(.*)"', commands).group(1)
    assert '\\"screen_busy\\"' in caps
    dispatch = _fn(commands, "static bool _dispatch(")
    assert '!strcmp(out, "busy")' in dispatch and "_handle_busy(val)" in dispatch
    assert "void      face_set_busy(const char *const *lines, int n);" in _src("include/sandy_face.h")


def test_the_lines_are_parsed_as_json_at_most_three_and_only_strings():
    commands = _src("sandy_commands.c")
    handle = _fn(commands, "static void _handle_busy(")
    assert "cJSON_Parse(val)" in handle and "cJSON_Delete(root)" in handle
    assert '"lines"' in handle and "cJSON_IsArray" in handle and "cJSON_IsString" in handle
    assert "FACE_BUSY_LINES" in handle
    assert re.search(r"#define FACE_BUSY_LINES\s+3\b", _src("include/sandy_face.h"))
    # Broken JSON leaves what is shown as it is; an empty list takes it away.
    assert "return;" in handle and "face_set_busy(lines, n)" in handle


def test_the_pill_is_her_cyan_above_her_brows_and_turns_every_few_seconds():
    face = face_source()
    assert re.search(r"#define BUSY_TURN_MS\s+4000\b", face)
    assert "s_busy = lv_label_create(lv_scr_act());" in _fn(face, "void build_face(")
    assert "lv_obj_set_style_border_color(s_busy, C_CYAN, 0);" in face
    assert "lv_obj_align(s_busy, LV_ALIGN_TOP_MID, 0, BUSY_Y);" in face
    assert "lv_label_set_long_mode(s_busy, LV_LABEL_LONG_WRAP);" in face   # shows whole (16 Dec)
    # Built before the owner's panel, so a card, a note or a picture covers it.
    assert face.index("s_busy = lv_label_create") < face.index("screen_lvgl_build(lv_scr_act());")
    tick = _fn(face, "void busy_timer_cb(")
    assert "BUSY_TURN_MS" in tick and "s_busy_n" in tick
    # The focus label owns the line above her brows while it shows.
    assert "s_focus_label_text[0]" in tick and "s_focus_phase" in tick


def test_a_line_is_copied_whole_letters_under_the_display_lock():
    face = face_source()
    setter = _fn(face, "void face_set_busy(")
    assert "xSemaphoreTake(s_mutex" in setter and "xSemaphoreGive(s_mutex)" in setter
    assert "copy_letters(" in setter and "screen_text_western_digits" in setter
    copy = _fn(face, "void copy_letters(")
    assert "& 0xC0) == 0x80" in copy


def test_the_version_is_bumped():
    from app.features.firmware_store import version_key
    declared = re.search(r'#define SANDY_FW_VERSION "([^"]+)"', _src("include/config.h")).group(1)
    assert version_key(declared) >= version_key("0.13.14")
    assert f"firmware `{declared}`" in (ROOT / "firmware" / "brain-core" / "HARDWARE.md").read_text()

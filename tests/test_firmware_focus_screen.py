"""Focus keeps her face on the screen (16 Dec 2026).

The focus ring took the whole screen five seconds out of ten. Now her real face stays all
session: the countdown is a ring on the screen's edge around it, the time is small under
her mouth, she glances at the ring now and then, her face follows the time, and a dot for
each finished round sits under the time. These checks read the source.
"""

from __future__ import annotations

import re
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "firmware" / "brain-core" / "main"
FACE = MAIN / "sandy_face.c"


def _src() -> str:
    return FACE.read_text(encoding="utf-8")


def _fn(src: str, sig: str) -> str:
    start = src.index(sig)
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        depth += {"{": 1, "}": -1}.get(src[j], 0)
        if depth == 0:
            return src[i:j + 1]
    raise AssertionError(f"unbalanced braces after {sig}")


def test_no_cover_swaps_with_her_face():
    src = _src()
    assert "s_focus_panel" not in src
    assert "5000" not in _fn(src, "static void focus_timer_cb(")


def test_the_ring_sits_on_the_screen_edge_behind_her_face():
    build = _fn(_src(), "static void build_face(")
    ring = build.index("s_focus_ring = lv_arc_create(lv_scr_act());")
    assert ring < build.index("s_eye_l = make_eye(")   # made first, so drawn behind her
    assert "lv_obj_set_size(s_focus_ring, TFT_WIDTH, TFT_HEIGHT);" in build


def test_the_time_is_small_under_her_mouth():
    build = _fn(_src(), "static void build_face(")
    assert "s_focus_time = lv_label_create(lv_scr_act());" in build
    assert "lv_obj_align(s_focus_time, LV_ALIGN_CENTER, 0, FOCUS_TIME_DY);" in build
    dy = int(re.search(r"#define FOCUS_TIME_DY\s+(\d+)", _src()).group(1))
    assert dy > 71 + 8   # below the mouth (MOUTH_DY and its stroke)
    assert "transform_zoom(s_focus_time" not in build


def test_ring_and_time_show_only_during_a_session():
    tick = _fn(_src(), "static void focus_timer_cb(")
    assert "lv_obj_add_flag(s_focus_ring, LV_OBJ_FLAG_HIDDEN);" in tick
    assert "lv_obj_add_flag(s_focus_time, LV_OBJ_FLAG_HIDDEN);" in tick


def test_she_glances_at_the_ring_now_and_then():
    drift = _fn(_src(), "static void drift_timer_cb(")
    assert "s_focus_phase != 0" in drift and "s_next_glance_ms" in drift
    assert "focus_ring_tip(" in drift          # towards where the ring ends now
    assert "!s_session_live" in drift          # not in the middle of a call
    tip = _fn(_src(), "static void focus_ring_tip(")
    assert "sinf(" in tip and "cosf(" in tip and "GAZE_MAX" in tip


def test_her_face_follows_the_time():
    src = _src()
    pick = _fn(src, "static int focus_face_for(")
    assert "phase == 2" in pick and "FOCUS_FACE_BREAK" in pick   # happy on a break
    assert "remaining * 5 < total" in pick                       # tired in the last fifth
    assert re.search(r"FOCUS_LOOK\[\] = \{\s*MOOD_FOCUSED, MOOD_BORED, MOOD_HAPPY\s*\}", src)
    mood = _fn(src, "static void mood_timer_cb(")
    assert "focus_face_for(" in mood and "!s_session_live" in mood
    assert "s_mood == MOOD_IDLE" in mood   # a mood of her own (a call, the app) still wins


def test_she_does_not_doze_off_in_a_session():
    assert "if (s_focus_phase != 0) return;" in _fn(_src(), "static void sleep_timer_cb(")
    setf = _fn(_src(), "void face_set_focus(")
    assert "s_mood == MOOD_SLEEPY" in setf   # a session wakes her


COMMANDS = MAIN / "sandy_commands.c"


def test_a_dot_for_each_planned_round_under_the_time():
    src = _src()
    build = _fn(src, "static void build_face(")
    assert "s_focus_dot[i] = lv_obj_create(lv_scr_act());" in build
    assert int(re.search(r"#define FOCUS_DOTS_MAX\s+(\d+)", src).group(1)) >= 12   # cycles cap
    dy = int(re.search(r"#define FOCUS_DOTS_DY\s+(\d+)", src).group(1))
    time_dy = int(re.search(r"#define FOCUS_TIME_DY\s+(\d+)", src).group(1))
    assert dy > time_dy   # under the number
    dots = _fn(src, "static void focus_dots_show(")
    assert "rounds" in dots and "done" in dots
    assert "0x21D07A" in dots   # a finished round fills green


def test_the_board_reads_the_round_counts_and_old_servers_draw_none():
    handle = _fn(COMMANDS.read_text(encoding="utf-8"), "static void _handle_focus(")
    assert '"\\"rounds\\":"' in handle and '"\\"rounds_done\\":"' in handle
    assert "face_set_focus(phase, remaining, total, rounds, done);" in handle


def test_what_he_is_focusing_on_shows_above_her_brows():
    src = _src()
    build = _fn(src, "static void build_face(")
    assert "s_focus_label = lv_label_create(lv_scr_act());" in build
    assert "lv_obj_set_style_text_font(s_focus_label, &lv_font_dejavu_16_persian_hebrew, 0);" in build
    assert "lv_label_set_long_mode(s_focus_label, LV_LABEL_LONG_WRAP);" in build   # shows whole (16 Dec)
    assert "lv_obj_set_style_base_dir(s_focus_label, LV_BASE_DIR_AUTO, 0);" in build   # RTL
    assert "lv_obj_align(s_focus_label, LV_ALIGN_TOP_MID" in build
    setl = _fn(src, "void face_set_focus_label(")
    assert "xSemaphoreTake(s_mutex" in setl and "screen_text_western_digits(" in setl
    tick = _fn(src, "static void focus_timer_cb(")
    assert "lv_obj_add_flag(s_focus_label, LV_OBJ_FLAG_HIDDEN);" in tick


def test_the_board_reads_the_label_with_a_json_parser():
    handle = _fn(COMMANDS.read_text(encoding="utf-8"), "static void _handle_focus(")
    assert 'cJSON_GetObjectItemCaseSensitive(root, "label")' in handle
    assert "face_set_focus_label(" in handle

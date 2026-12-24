"""A reminder on the robot's screen keeps her face (16 Dec 2026).

A reminder used to be a white line on a black panel over her whole face. Now the server
sends a note (``note:{"text","time","hold"}``) to a board that says it draws one: her small
face stays on top, and the text sits in a cyan bubble under it with the time in cyan. It
leaves after its hold (30 s), when he starts talking to her, or when anything else is shown.
Every other screen keeps her too: her dark head and its outline behind a line, a card or a
code, and her eyes peeking up over a picture or a number. These checks read the sources.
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


def _hex(src: str, name: str) -> str:
    m = re.search(rf"#define {name}\s+lv_color_hex\((0x[0-9A-Fa-f]+)\)", src)
    assert m, name
    return m.group(1).upper()


def test_the_board_says_it_draws_a_note_and_routes_it():
    commands = _src("sandy_commands.c")
    caps = re.search(r'#define FACE_CAPS "(.*)"', commands).group(1)
    assert '\\"screen_note\\"' in caps
    screen = _fn(commands, "static void _handle_screen(")
    assert 'strncmp(val, "note:", 5)' in screen and "screen_show_note(val + 5)" in screen
    assert "bool screen_show_note(const char *json);" in _src("include/sandy_screen.h")


def test_a_note_holds_thirty_seconds_unless_told_five_to_a_hundred_and_twenty():
    src = _src("sandy_screen.c")
    assert re.search(r"#define NOTE_HOLD_DEF_S\s+30\b", src)
    assert re.search(r"#define NOTE_HOLD_MIN_S\s+5\b", src)
    assert re.search(r"#define NOTE_HOLD_MAX_S\s+120\b", src)
    show = _fn(src, "bool screen_show_note(")
    assert "NOTE_HOLD_MIN_S" in show and "NOTE_HOLD_MAX_S" in show
    assert "s_note_until" in show and "hold_s * 1000000" in show
    assert "s_note_in_call = in_call();" in show


def test_a_note_leaves_after_its_hold_or_when_he_talks_to_her():
    tick = _fn(_src("sandy_screen.c"), "void screen_lvgl_tick(")
    assert "s_note_on && (now >= s_note_until || (!s_note_in_call && in_call()))" in tick
    assert "note_leave();" in tick


def test_a_leaving_note_takes_down_only_itself():
    src = _src("sandy_screen.c")
    assert "s_exit_seq = screen_shown();" in _fn(src, "static void note_leave(")
    assert "if (screen_shown() == s_exit_seq) screen_dismiss();" in _fn(src, "static void note_left(")
    # Whatever is put up next stops the leaving note's slide, so its end never runs.
    clear = _fn(src, "static void panel_clear(")
    assert "lv_anim_del(s_bubble, NULL);" in clear


def test_anything_else_shown_ends_the_note():
    src = _src("sandy_screen.c")
    for sig in ("void screen_show_text(", "void screen_show_qr(", "void screen_dismiss(",
                "bool screen_show_card(", "bool screen_image_end("):
        assert re.search(r"s_note_on\s*=\s*false;", _fn(src, sig)), sig


def test_her_small_face_stays_over_the_note_with_the_time_in_cyan():
    src = _src("sandy_screen.c")
    note = _fn(src, "static void draw_note(")
    assert "face_on_top();" in note and "bubble_show(BUBBLE_Y" in note
    assert "s_note_time_text" in note
    build = _fn(src, "void screen_lvgl_build(")
    assert "lv_obj_set_style_text_color(s_note_time, C_CYAN, 0);" in build
    assert "mini_face_build(&s_face, s_panel, FACE_D, true);" in build


def test_every_screen_keeps_her():
    src = _src("sandy_screen.c")
    build = _fn(src, "void screen_lvgl_build(")
    assert "lv_obj_set_style_bg_color(s_panel, C_BG, 0);" in build
    assert "lv_color_black()" not in build.split("s_head = ")[0]
    assert "face_on_top();" in _fn(src, "static void draw_text(")
    assert "face_peek();" in _fn(src, "static void draw_image(")
    card = _fn(src, "static void card_draw(")
    assert "face_peek();" in card and "C_CYAN" in card


def test_the_small_face_is_the_big_one_in_her_colours():
    face, mini, screen = face_source(), _src("sandy_mini_face.c"), _src("sandy_screen.c")
    assert _hex(mini, "MF_CYAN") == _hex(face, "C_CYAN") == _hex(screen, "C_CYAN")
    assert _hex(mini, "MF_SOCKET") == _hex(face, "C_SOCKET")
    assert _hex(mini, "MF_PUPIL") == _hex(face, "C_PUPIL")
    assert _hex(screen, "C_BG") == _hex(face, "C_BG")
    big_eye = int(re.search(r"#define EYE_W\s+(\d+)", face).group(1))
    assert int(re.search(r"#define MF_BIG\s+(\d+)", mini).group(1)) == big_eye
    iris = re.search(r"#define MF_IRIS\s+(0x[0-9A-Fa-f]+)", mini).group(1)
    assert iris.upper() == re.search(r"#define IR_BLUE\s+(0x[0-9A-Fa-f]+)", face).group(1).upper()


def test_a_size_change_redraws_only_a_line():
    set_size = _fn(_src("sandy_screen.c"), "void screen_set_size(")
    assert "if (s_text_up)" in set_size


def test_the_build_with_notes_has_a_new_version():
    """0.13.10 is on the robot; the build with notes must be newer to be offered."""
    from app.features.firmware_store import version_key
    root = Path(__file__).resolve().parents[1]
    declared = re.search(r'#define SANDY_FW_VERSION "([^"]+)"',
                         (root / "firmware/brain-core/main/include/config.h").read_text()).group(1)
    assert version_key(declared) > version_key("0.13.10")
    assert f"firmware `{declared}`" in (root / "firmware/brain-core/HARDWARE.md").read_text()

"""Her small moves between tasks, on the robot (0.13.15, 16 Dec 2026).

The server sends `<id>/idle` with `{"move":"...","line":"...","ms":N}` every few
minutes (`features/idle_life`). The board says it plays them (`idle_life`), knows every move
the server can pick, plays one by itself in a light timer while blink, drift and breathing
wait, never over a call (but his welcome home), the app's mood or a focus session, and puts
her face back when it ends. A line shows in the busy pill only while no busy line needs it.
These checks read the sources.
"""

from __future__ import annotations

import re
from pathlib import Path

from app.features import idle_life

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


def test_the_board_says_it_plays_moves_and_routes_them():
    commands = _src("sandy_commands.c")
    caps = re.search(r'#define FACE_CAPS "(.*)"', commands).group(1)
    assert f'\\"{idle_life.CAPABILITY}\\"' in caps
    dispatch = _fn(commands, "static bool _dispatch(")
    assert f'!strcmp(out, "{idle_life.CHANNEL}")' in dispatch and "_handle_idle(val)" in dispatch
    handler = _fn(commands, "static void _handle_idle(")
    assert "face_idle_beat(" in handler and "cJSON_Delete(root)" in handler


def test_every_move_the_server_picks_is_known_on_the_board():
    face = _src("sandy_face.c")
    table = face[face.index("LIFE_MOVES[] = {"):]
    table = table[:table.index("};")]
    known = set(re.findall(r'\{"([a-z_]+)",', table))
    server = set(idle_life.QUIRKS) | {
        idle_life.GLANCE_MOVE, idle_life.WAIT_MOVE, idle_life.WELCOME_MOVE,
        idle_life.BORED_MOVE, idle_life.PARTY_MOVE, idle_life.CRESCENT_MOVE,
    }
    assert server <= known, server - known
    assert len(known) >= 30   # twenty-odd moves of her own, plus peeks, welcomes and occasions


def test_a_move_plays_in_a_light_timer_and_the_others_wait():
    face = _src("sandy_face.c")
    assert "lv_timer_create(life_timer_cb, LIFE_TICK_MS, NULL)" in face
    assert re.search(r"#define LIFE_TICK_MS\s+40\b", face)
    for timer in ("static void blink_timer_cb(", "static void drift_timer_cb(",
                  "static void breathe_timer_cb("):
        assert "if (s_life_on)" in _fn(face, timer), timer
    mood = _fn(face, "static void mood_timer_cb(")
    assert "!s_life_on" in mood


def test_a_move_never_plays_over_a_call_the_apps_mood_or_a_focus():
    face = _src("sandy_face.c")
    allowed = _fn(face, "static bool life_allowed(")
    assert "s_mood_from_app" in allowed and "s_focus_phase != 0" in allowed
    assert "if (s_session_live) return move == LIFE_WELCOME;" in allowed
    tick = _fn(face, "static void life_timer_cb(")
    assert "life_end();" in tick and "s_mood_from_app" in tick


def test_a_move_puts_her_face_back_and_she_dozes_again_soon():
    face = _src("sandy_face.c")
    end = _fn(face, "static void life_end(")
    for undo in ("life_shift(0, 0)", "life_pupils(0, 0)", "apply_look(s_mood)",
                 "lv_obj_add_flag(s_fly, LV_OBJ_FLAG_HIDDEN)", "s_life_on = false"):
        assert undo in end, undo
    start = _fn(face, "static void life_start(")
    assert "LIFE_DOZE_AGAIN_MS" in start and "FACE_SLEEP_AFTER_MS" in start


def test_a_line_is_copied_whole_under_the_display_lock_and_shows_in_the_pill():
    face = _src("sandy_face.c")
    setter = _fn(face, "void face_idle_beat(")
    assert "xSemaphoreTake(s_mutex" in setter and "xSemaphoreGive(s_mutex)" in setter
    assert "copy_letters(" in setter and "screen_text_western_digits" in setter
    assert "LIFE_PEEK" in setter   # a line with a move she lacks still shows
    busy = _fn(face, "static void busy_timer_cb(")
    assert "s_glance_text[0]" in busy and "n == 0 && !covered" in busy
    assert "void      face_idle_beat(const char *move, const char *line, int ms, bool talk);" in _src(
        "include/sandy_face.h")


def test_the_version_is_bumped():
    from app.features.firmware_store import version_key
    declared = re.search(r'#define SANDY_FW_VERSION "([^"]+)"', _src("include/config.h")).group(1)
    assert version_key(declared) >= version_key("0.13.15")
    assert f"firmware `{declared}`" in (ROOT / "firmware" / "brain-core" / "HARDWARE.md").read_text()

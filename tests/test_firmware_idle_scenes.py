"""Her moves last, join into scenes and answer what is said (0.13.18, 16 Dec 2026).

A beat's `ms` is how long the server wants it: a move that can go on plays that long (up to its
cap), one with an end plays again until the time is up. Moves joined with "+" are a scene, one
after another, each for its own ":ms". The fly's chase lasts as long as the beat, the catch at
its end. A beat with "talk" comes from her answer in a chat or a call and may play over the
call. Two new moves: she wraps herself in a blanket when cold, and «good night» puts her to
sleep (on a call, once it ends). Between moves by day she stays awake longer than the server's
gap, so his robot shows her moves and not her sleepy face. These checks read the sources.
"""

from __future__ import annotations

import re
from pathlib import Path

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


def _moves() -> dict:
    face = _src("sandy_face.c")
    rows = re.findall(r'\{"(\w+)",\s*LIFE_\w+,\s*(\d+),\s*(\w+),\s*\'([RS])\'\}', face)
    hum_cap = int(re.search(r"#define LIFE_HUM_MAX_MS\s+(\d+)", face).group(1))
    return {name: (int(ms), hum_cap if cap == "LIFE_HUM_MAX_MS" else int(cap), kind)
            for name, ms, cap, kind in rows}


def test_every_move_has_a_cap_and_a_kind():
    moves = _moves()
    assert len(moves) >= 32
    for name, (ms, cap, _kind) in moves.items():
        assert cap >= ms, name


def test_the_fly_chase_and_the_dance_can_go_on():
    moves = _moves()
    assert moves["fly"][2] == "S" and moves["fly"][1] >= 15000
    assert moves["dance"][2] == "S" and moves["dance"][1] >= 10000
    frame = _fn(_src("sandy_face.c"), "static void life_frame(")
    fly = frame[frame.index("case LIFE_FLY:"):frame.index("case LIFE_GIGGLE:")]
    assert "dur - 700" in fly and "3300" not in fly


def test_a_beat_s_ms_lengthens_or_repeats_the_move():
    play = _fn(_src("sandy_face.c"), "static void life_play(")
    assert "kind == 'S'" in play and "s_life_dur = ms" in play
    assert "kind == 'R'" in play and "s_life_reps" in play
    nxt = _fn(_src("sandy_face.c"), "static void life_next(")
    assert "s_life_reps" in nxt and "s_chain" in nxt


def test_a_scene_is_moves_joined_with_a_plus():
    beat = _fn(_src("sandy_face.c"), "void face_idle_beat(")
    assert "'+'" in beat and "':'" in beat and "LIFE_CHAIN_MAX" in beat
    timer = _fn(_src("sandy_face.c"), "static void life_timer_cb(")
    assert "s_chain_pending_n" in timer and "life_next(" in timer


def test_her_answer_s_move_plays_over_a_call():
    face = _src("sandy_face.c")
    allowed = _fn(face, "static bool life_allowed(")
    assert "if (talk) return true;" in allowed
    assert "s_mood_from_app || s_focus_phase != 0" in allowed.split("if (talk)")[0]
    commands = _src("sandy_commands.c")
    assert '"talk"' in commands and "cJSON_IsTrue(talk)" in commands
    assert "bool talk" in _src("include/sandy_face.h")


def test_new_moves_blanket_and_sleep():
    moves = _moves()
    assert "blanket" in moves and "sleep" in moves
    face = _src("sandy_face.c")
    assert "s_blanket" in _fn(face, "static void life_end(")
    nxt = _fn(face, "static void life_next(")
    assert "LIFE_SLEEP" in nxt and "MOOD_SLEEPY" in nxt and "s_sleep_asked" in nxt
    assert "s_sleep_asked" in _fn(face, "static void sleep_timer_cb(")


def test_she_stays_awake_between_moves_by_day():
    face = _src("sandy_face.c")
    again = int(re.search(r"#define LIFE_DOZE_AGAIN_MS\s+(\d+)", face).group(1))
    assert again >= 3 * 60 * 1000


def test_the_board_says_it_plays_scenes():
    assert '\\"idle_scenes\\"' in _src("sandy_commands.c")

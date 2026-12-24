"""She keeps moving between the server's beats (0.13.19, 20 Dec 2026).

His words: «خلي ساندي فعلا احيا يعني دايما تعمل حركات ... بدي معظم الوقت ٩٥ فالمية واكتر بتتفاعل».
The server ticks once a minute, so a beat alone leaves her still most of the minute. A beat may
now carry `fill` (moves she may play by herself, comma separated, repeats weigh more), `gap` (the
rest between two of them) and `for` (how long the fill holds): after each move, a short rest,
then one of the fill moves at random, never the same one twice running, until `for` runs out,
so a server or robot that stops talking never leaves her moving for ever. "still" ends the fill
too. Her heartbeat says `idle_fill`. These checks read the sources.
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


def test_the_header_offers_the_fill():
    head = (MAIN / "include" / "sandy_face.h").read_text(encoding="utf-8")
    assert "void      face_idle_fill(const char *moves, int gap_ms, int for_ms);" in head


def test_the_handler_reads_fill_gap_and_for_and_says_idle_fill():
    commands = _src("sandy_commands.c")
    handler = _fn(commands, "static void _handle_idle(")
    for key in ('"fill"', '"gap"', '"for"'):
        assert key in handler
    assert "face_idle_fill(" in handler
    assert re.search(r'#define FACE_CAPS .*\\"idle_fill\\"', commands)


def test_the_fill_is_bounded_and_ends():
    face = face_source()
    assert re.search(r"#define LIFE_FILL_MAX\s+\d+", face)
    assert re.search(r"#define LIFE_FILL_GAP_MIN_MS\s+\d+", face)
    assert re.search(r"#define LIFE_FILL_FOR_MAX_MS\s+\d+", face)
    fill = _fn(face, "void face_idle_fill(")
    assert "xSemaphoreTake(s_mutex" in fill and "LIFE_FILL_MAX" in fill
    assert "LIFE_FILL_FOR_MAX_MS" in fill and "LIFE_FILL_GAP_MIN_MS" in fill
    beat = _fn(face, "void face_idle_beat(")
    still = beat[beat.index("\"still\""):beat.index("if (held) xSemaphoreGive")]
    assert "s_fill_pending_n = 0" in still or "s_fill_stop = true" in still


def test_between_moves_she_rests_a_little_then_plays_a_fill_move():
    face = face_source()
    tick = _fn(face, "void life_timer_cb(")
    assert "life_fill_next(" in tick
    nxt = _fn(face, "static void life_fill_next(")
    assert "s_fill_until_ms" in nxt and "s_fill_next_ms" in nxt
    assert "esp_random()" in nxt and "s_fill_last" in nxt   # never the same twice running
    assert "life_start(" in nxt and "LIFE_FILL_MS" in nxt
    # A fill move is hers alone: no line from an older beat shows again with it.
    assert "s_glance_pending[0] = '\\0'" in tick or "s_glance_pending[0] = 0" in tick


def test_the_version_moved_on():
    cfg = (MAIN / "include" / "config.h").read_text(encoding="utf-8")
    # At least the version that brought the fill: a later firmware carries it too.
    from app.features.firmware_store import version_key
    declared = re.search(r'#define SANDY_FW_VERSION "([^"]+)"', cfg).group(1)
    assert version_key(declared) >= version_key("0.13.19")

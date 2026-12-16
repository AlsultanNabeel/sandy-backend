"""Focus mode keeps her (16 Dec 2026).

The focus ring took the whole screen for five seconds out of ten, on a grey track, with
nothing of her in it. Now her small eyes sit under the time inside the ring: they open
as the ring comes in, look up at the time while he focuses and ahead on a break, blink,
and close just before her big face comes back. The track is her dark cyan. These checks
read the source.
"""

from __future__ import annotations

import re
from pathlib import Path

FACE = Path(__file__).resolve().parent.parent / "firmware" / "brain-core" / "main" / "sandy_face.c"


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


def test_her_eyes_are_inside_the_focus_ring():
    build = _fn(_src(), "static void build_face(")
    assert re.search(r"mini_face_build\(&s_focus_eyes, s_focus_panel, FOCUS_EYES_D, false\);", build)
    assert "0x1A1A1A" not in build   # the grey track is her dark cyan now


def test_they_open_as_the_ring_comes_in_and_close_before_her_face_returns():
    tick = _fn(_src(), "static void focus_timer_cb(")
    shown = tick[tick.index("if (hidden)"):]
    assert "mini_face_open(&s_focus_eyes" in shown
    assert "mini_face_close(&s_focus_eyes);" in tick
    assert "mini_face_tick(&s_focus_eyes" in tick


def test_they_look_up_at_the_time_while_he_focuses_and_ahead_on_a_break():
    tick = _fn(_src(), "static void focus_timer_cb(")
    assert re.search(r"mini_face_look\(&s_focus_eyes, 0, phase == 2 \? 0 : -FOCUS_EYES_D\);", tick)

"""She hums along all through the radio, on the robot (0.13.16, 16 Dec 2026).

The server sends a hum when a station starts on her and again every minute while it plays
alone on her pill, each one `RADIO_HUM_MS` long so it lasts past the next, and "still" when the
station stops (`features/idle_life`). The board plays a hum for the beat's `ms` (with a cap), a
new hum while she hums only lengthens it (no restart, no jump), she blinks now and then inside a
long hum, the hum moves only her pupils and mouth (small redraws while audio plays), and
"still" ends whatever move is under way. These checks read the sources.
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


def _case(frame: str, name: str) -> str:
    start = frame.index(f"case {name}:")
    end = frame.index("break;", start)
    return frame[start:end]


def test_a_hum_lasts_the_beats_ms_with_a_cap_that_covers_the_server_s():
    face = _src("sandy_face.c")
    cap = int(re.search(r"#define LIFE_HUM_MAX_MS\s+(\d+)", face).group(1))
    assert cap >= idle_life.RADIO_HUM_MS > idle_life.RADIO_HUM_GAP_S * 1000
    # A hum goes on (S) for the beat's ms, up to its cap in the moves' table.
    row = re.search(r'\{"hum",\s*LIFE_HUM,\s*\d+,\s*(\w+),\s*\'S\'\}', face)
    assert row and row.group(1) == "LIFE_HUM_MAX_MS"


def test_a_hum_while_she_hums_only_lengthens_it():
    setter = _fn(_src("sandy_face.c"), "static void life_timer_cb(")
    assert "s_life == LIFE_HUM" in setter and "s_life_dur" in setter


def test_still_ends_the_move_under_way():
    face = _src("sandy_face.c")
    beat = _fn(face, "void face_idle_beat(")
    assert f'"{idle_life.STILL_MOVE}"' in beat and "s_life_stop" in beat
    timer = _fn(face, "static void life_timer_cb(")
    assert "s_life_stop" in timer and "life_end()" in timer


def test_the_hum_blinks_and_moves_only_small_things():
    frame = _fn(_src("sandy_face.c"), "static void life_frame(")
    hum = _case(frame, "LIFE_HUM")
    assert "life_shift(" not in hum            # no whole-face redraw every 40 ms over the radio
    assert "life_pupils(" in hum and "life_eyes(" in hum   # a sway of the eyes and a blink


def test_the_version_is_bumped():
    from app.features.firmware_store import version_key
    declared = re.search(r'#define SANDY_FW_VERSION "([^"]+)"', _src("include/config.h")).group(1)
    assert version_key(declared) >= version_key("0.13.16")
    assert f"firmware `{declared}`" in (ROOT / "firmware" / "brain-core" / "HARDWARE.md").read_text()

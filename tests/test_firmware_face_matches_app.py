"""The robot's face is the app's and the film's Sandy (13 Dec 2026): the screen is her head from
ios SandyRobot.swift (a 110×172 drawing, its head 90×76 around 55,62) scaled 2.6 times. A dark
socket with a cyan ring, a cyan iris that stays put, a dark pupil that looks around under two
fixed glints, thin pale brows and a thin cyan mouth. It used to be white eyes with a moving
blue iris and thick white brows and mouth. These checks read the sources."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FACE = ROOT / "firmware" / "brain-core" / "main" / "sandy_face.c"
APP = ROOT / "ios" / "SandyApp" / "Features" / "Sandy" / "SandyRobot.swift"
SCALE = 2.6


def _face() -> str:
    return FACE.read_text(encoding="utf-8")


def _define(name: str) -> int:
    m = re.search(rf"^#define {name}\s+(\d+)", _face(), re.M)
    assert m, name
    return int(m.group(1))


def _fn(src: str, sig: str) -> str:
    start = src.index(sig)
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise AssertionError(f"unbalanced braces after {sig}")


def _near(px: int, drawing: float, slack: float = 2) -> bool:
    return abs(px - drawing * SCALE) <= slack


def test_the_eyes_have_the_app_s_proportions():
    app = APP.read_text(encoding="utf-8")
    # The app's own numbers, so a change there shows here.
    assert "let LX: CGFloat = 34, LY: CGFloat = 57" in app
    assert "CGRect(x: cx - 18, y: cy - 18, width: 36, height: 36)" in app      # socket
    assert "CGRect(x: cx - 15, y: cy - 15, width: 30, height: 30)" in app      # iris
    assert "CGRect(x: pcx - 10, y: pcy - 9, width: 20, height: 18)" in app     # pupil
    assert _near(_define("EYE_W"), 36) and _define("EYE_W") == _define("EYE_H")
    assert _near(_define("IRIS_D"), 30)
    assert _near(_define("PUPIL_W"), 20) and _near(_define("PUPIL_H"), 18)
    assert _near(_define("GLOSS_D"), 11)
    assert _near(_define("EYE_DX"), 21)                     # 34 and 76 around 55
    assert _near(_define("EYE_CY") - 120, 57 - 62)
    assert _near(_define("BROW_W"), 26) and _near(_define("BROW_H"), 3)
    assert _near(_define("MOUTH_DY"), 89.5 - 62)
    assert _near(_define("MOUTH_LINE"), 3)
    assert _near(_define("HEAD_RADIUS"), 22)


def test_the_colours_are_the_app_s():
    f = _face()
    assert "Color(light: 0x0077B6, dark: 0x00D4FF)" in (
        ROOT / "ios" / "SandyApp" / "DesignSystem" / "Theme.swift").read_text(encoding="utf-8")
    assert "#define C_CYAN      lv_color_hex(0x00D4FF)" in f
    assert "C_SCLERA" not in f                               # no white eyes
    eye = _fn(f, "static lv_obj_t *make_eye(")
    assert "C_SOCKET" in eye and "lv_obj_set_style_border_color(eye, C_CYAN, 0)" in eye
    assert "lv_obj_set_style_outline_color(eye, C_CYAN, 0)" in eye   # the glow
    build = _fn(f, "static void build_face(")
    assert "lv_obj_set_style_bg_color(brow, C_BROW, 0)" in build
    assert "lv_obj_set_style_bg_color(s_mouth_bar, C_CYAN, 0)" in build
    assert "lv_obj_set_style_arc_color(s_mouth_arc, C_CYAN, LV_PART_INDICATOR)" in build
    assert "C_WHITE" not in build[:build.index("s_focus_time = lv_label_create")]   # nothing white on the face
    assert "LV_GRAD_DIR_VER" in _fn(f, "static void iris_set_color(")


def test_the_pupil_looks_around_and_the_iris_and_glints_stay():
    f = _face()
    drift = _fn(f, "static void drift_timer_cb(")
    assert "s_pupil_l" in drift and "s_pupil_r" in drift
    assert "s_iris_l" not in drift and "s_iris_r" not in drift
    assert "GAZE_MAX" in drift
    build = _fn(f, "static void build_face(")
    # Drawn in the app's order, all in the socket: iris, pupil, then the glints over it.
    loop = build[build.index("for (int i = 0; i < 2; i++)"):]
    order = [loop.index(k) for k in ("lv_obj_t *iris = lv_obj_create(eye)",
                                     "lv_obj_t *pupil = lv_obj_create(eye)",
                                     "lv_obj_t *gloss = lv_obj_create(eye)",
                                     "lv_obj_t *gloss2 = lv_obj_create(eye)")]
    assert order == sorted(order)


def test_the_speaking_mouth_is_the_app_s_pill():
    f = _face()
    lip = _fn(f, "static void lipsync_timer_cb(")
    assert "8 + lvl * 34 / 100" in lip                       # drawing 3..16 high
    assert "68 - (h - 8) * 13 / 34" in lip                   # drawing 26..21 wide
    assert "s_mouth_o_in" not in f                           # the old ring-in-a-ring is gone
    build = _fn(f, "static void build_face(")
    assert "lv_obj_set_style_border_color(s_mouth_o, C_CYAN, 0)" in build

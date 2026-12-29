"""The robot's new look on a computer: the painter's and the rig's own C files, compiled with this
machine's compiler. They know nothing of the board, so what runs here is what runs there."""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BRAIN = ROOT / "firmware/brain-core"
MAIN = BRAIN / "main"
POSES = ROOT / "ios/SandyApp/Resources/sandy_poses.json"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

GLUE = r"""
#include <stdlib.h>
#include <string.h>
#include "sandy_home_paint.h"
#define SIDE HOME_SIDE

static home_rig_t rig;
static home_paint_t *paint;
static home_frame_t frame;
static home_rect_t again;           // what the last frame asks to be drawn again
static uint8_t light[60 * 40];

int moods(void) { return HOME_MOODS; }
int plays(void) { return HOME_PLAYS; }
int mood_named(const char *n) { return home_mood_named(n); }
int play_named(const char *n) { return home_play_named(n); }
float play_seconds(int play, float s) { return home_play_seconds(play, s); }

void start(const uint8_t *room, int mood) {
    free(paint);
    paint = malloc(home_paint_size());
    home_paint_init(paint, room);
    home_rig_init(&rig, mood);
}
void mood(int m) { home_rig_mood(&rig, m); }
void play(int p, float s) { home_rig_play(&rig, p, s); }
int playing(void) { return home_rig_playing(&rig); }
void go_on(float dt, float loud) {
    rig.loudness = loud;
    home_rig_step(&rig, dt);
    home_rig_frame(&rig, &frame);
    again = home_paint_frame(paint, &frame);
}
void area(int x1, int y1, int x2, int y2, uint16_t *out) {
    home_paint(paint, (home_rect_t){ (int16_t)x1, (int16_t)y1, (int16_t)x2, (int16_t)y2 }, out, x2 - x1 + 1, 0);
}
// A white card of 60 by 40 on the wall, or nothing.
void wall(int on) {
    memset(light, 255, sizeof(light));
    const home_wall_t w = { light, 150, 10, 60, 40 };
    home_paint_wall(paint, on ? &w : NULL);
}

// Runs `frames` pictures the way the robot does, drawing only what each asks for, in strips; the
// number of pixels that then differ from the whole picture drawn at once.
int drift(int frames) {
    static uint16_t shown[SIDE * SIDE], whole[SIDE * SIDE], strip[SIDE * SIDE];
    int off = 0;
    for (int k = 0; k < frames; k++) {
        go_on(1 / 15.0f, (float)(k % 9) / 8);
        const int x1 = again.x1 & ~3, x2 = again.x2 | 3, w = x2 - x1 + 1;
        for (int y = again.y1 & ~3; again.x2 >= again.x1 && y <= again.y2; y += 19) {
            const int end = y + 18 < SIDE ? y + 18 : SIDE - 1;
            area(x1, y, x2, end, strip);
            for (int r = y; r <= end; r++) memcpy(&shown[r * SIDE + x1], &strip[(r - y) * w], (size_t)w * 2);
        }
        if (k % 5) continue;
        area(0, 0, SIDE - 1, SIDE - 1, whole);
        for (int i = 0; i < SIDE * SIDE; i++) off += shown[i] != whole[i];
    }
    return off;
}
"""


def build(folder: Path) -> ctypes.CDLL:
    if not CC:
        pytest.skip("no C compiler")
    subprocess.run([sys.executable, str(BRAIN / "tools/home_poses.py"), str(POSES), str(folder)], check=True)
    (folder / "glue.c").write_text(GLUE, encoding="utf-8")
    out = folder / "home.so"
    done = subprocess.run(
        [CC, "-std=gnu17", "-O2", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers", "-fPIC", "-shared",
         f"-I{folder}", f"-I{MAIN / 'include'}", f"-I{MAIN}", str(folder / "glue.c"),
         *[str(f) for f in sorted(MAIN.glob("sandy_home_*.c"))], "-lm", "-o", str(out)],
        capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    lib = ctypes.CDLL(str(out))
    lib.play_seconds.restype = ctypes.c_float
    lib.play_seconds.argtypes = [ctypes.c_int, ctypes.c_float]
    lib.play.argtypes = [ctypes.c_int, ctypes.c_float]
    lib.go_on.argtypes = [ctypes.c_float, ctypes.c_float]
    return lib

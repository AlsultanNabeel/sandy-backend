"""The Sandy who lives inside the screen, as the robot draws her (`sandy_home_*.c`): every mood and
every move of the approved design, only what changed drawn again, her voice as light."""
from __future__ import annotations

import ctypes
import json
import re

import pytest
from new_look_host import MAIN, POSES, build

SIDE = 240
ROOM = (MAIN / "home/room.bin").read_bytes()
FACE = (MAIN / "sandy_face.c").read_text(encoding="utf-8")
LIFE = (MAIN / "sandy_face_life.c").read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def lib(tmp_path_factory):
    return build(tmp_path_factory.mktemp("home"))


def picture(lib, x1=0, y1=0, x2=SIDE - 1, y2=SIDE - 1):
    out = (ctypes.c_uint16 * ((x2 - x1 + 1) * (y2 - y1 + 1)))()
    lib.area(x1, y1, x2, y2, out)
    return list(out)


def go(lib, seconds, loud=0.0):
    for _ in range(int(seconds * 15)):
        lib.go_on(1 / 15, loud)


def rgb(p):
    return p >> 11, p >> 5 & 63, p & 31


def test_she_has_every_mood_move_and_scene_of_the_design(lib):
    table = json.loads(POSES.read_text(encoding="utf-8"))
    assert all(lib.mood_named(m.encode()) >= 0 for m in table["moods"])
    assert all(lib.play_named(p.encode()) >= 0 for p in [*table["moves"], *table["scenes"]])
    assert lib.mood_named(b"nothing_like_it") == lib.play_named(b"nothing_like_it") == -1


def test_every_mood_and_move_the_robot_is_sent_has_its_pose(lib):
    moods = re.findall(r'\{"(\w+)",\s*MOOD_\w+\}', FACE)
    moves = re.findall(r'\{"(\w+)",\s*LIFE_\w+,\s*\d+,', LIFE)
    assert len(moods) == 26 and len(moves) == 32
    assert [m for m in moods if lib.mood_named(m.encode()) < 0] == []
    assert [m for m in moves if lib.play_named(m.encode()) < 0] == []


def test_only_what_changed_is_drawn_again_and_the_picture_stays_whole(lib):
    """Every mood and move, seven seconds each: strips drawn like the robot's, against the whole."""
    for mood in range(lib.moods()):
        lib.start(ROOM, mood)
        assert lib.drift(100) == 0, f"mood {mood}"
    for play in range(lib.plays()):
        lib.start(ROOM, 0)
        lib.play(play, 0)
        assert lib.drift(100) == 0, f"play {play}"


def test_any_part_of_the_screen_is_the_same_drawn_alone(lib):
    lib.start(ROOM, lib.mood_named(b"love"))
    go(lib, 2)
    whole = picture(lib)
    for x1, y1, x2, y2 in ((0, 0, 0, 0), (37, 81, 142, 99), (3, 2, 238, 201), (101, 0, 102, 239), (90, 118, 239, 239)):
        part = picture(lib, x1, y1, x2, y2)
        want = [whole[y * SIDE + x] for y in range(y1, y2 + 1) for x in range(x1, x2 + 1)]
        assert part == want, (x1, y1, x2, y2)


def test_her_voice_is_light_where_a_mouth_would_be(lib):
    def lips(loud, mood=b"speaking"):
        lib.start(ROOM, lib.mood_named(mood))
        go(lib, 1.5, loud)
        near = picture(lib, 110, 134, 131, 143)   # under her eyes
        return max(rgb(p)[0] for p in near)
    assert lips(0.0) < 12 < 28 < lips(0.7)
    assert lips(0.7, b"happy") > 28            # a call's reply with a mood of its own shines too


def test_a_move_ends_and_she_is_back_in_her_mood(lib):
    lib.start(ROOM, 0)
    nod = lib.play_named(b"nod")
    lib.play(nod, 0)
    assert lib.playing()
    go(lib, lib.play_seconds(nod, 0) + 0.2)
    assert not lib.playing()
    dance = lib.play_named(b"dance")
    assert lib.play_seconds(dance, 12) > lib.play_seconds(dance, 0)   # the part that can goes on


def test_the_check_is_drawn_only_for_a_reminder_that_was_done(lib):
    def green(play):
        lib.start(ROOM, 0)
        lib.play(lib.play_named(play), 0)
        most = 0
        for _ in range(12):
            go(lib, 0.4)
            seen = [rgb(p) for p in picture(lib)]
            most = max(most, sum(1 for r, g, b in seen if g > 48 and r < 16 and b < 25))
        return most
    assert green(b"reminder_added") == 0
    assert green(b"reminder_done") > 40


def test_her_wall_is_empty_until_something_hangs_there(lib):
    lib.start(ROOM, 0)
    go(lib, 1)
    bare = picture(lib, 150, 10, 209, 49)
    lib.wall(1)
    go(lib, 0.1)
    hung = picture(lib, 150, 10, 209, 49)
    assert sum(map(sum, map(rgb, hung))) > 2 * sum(map(sum, map(rgb, bare)))
    lib.wall(0)
    go(lib, 0.1)
    assert all(sum(rgb(p)) < 60 for p in picture(lib, 150, 10, 209, 49))

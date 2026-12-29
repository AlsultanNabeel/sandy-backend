"""The one table of Sandy's poses (`ios/SandyApp/Resources/sandy_poses.json`): every mood the server
can send has a pose, and every pose names only what the table has."""

from __future__ import annotations

import json
from pathlib import Path

from app.api.voice_ws import face
from app.features import face_events, node_provision

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "ios" / "SandyApp"
TABLE = json.loads((APP / "Resources" / "sandy_poses.json").read_text(encoding="utf-8"))
PLAYS = {**TABLE["moves"], **TABLE["scenes"]}
ACTS = {**TABLE["moods"], **PLAYS}


def test_every_mood_the_server_sends_has_a_pose():
    sent = set(node_provision.ROBOT_MOODS) | {m for m, _ in face_events.EVENTS.values()} | {face.AFTER_DEFAULT}
    assert sent <= set(TABLE["moods"])


def test_the_table_names_only_what_it_has():
    known = {"place": "places", "prop": "props", "sign": "signs", "hat": "hats", "draw": "drawings"}
    for name, act in ACTS.items():
        for change in [act.get("pose", {}), *(b["set"] for b in act.get("beats", []))]:
            for key, value in change.items():
                if isinstance(value, str):
                    assert key in known, f"{name}: {key}"
                    assert value in TABLE[known[key]] or value in ("", "none"), f"{name}: {key} {value}"


def test_a_mood_goes_on_and_a_move_or_a_scene_ends():
    assert not set(TABLE["moods"]) & set(PLAYS) - {"shy"}   # shy is a mood and a small move
    for name, act in TABLE["moods"].items():
        assert "len" not in act and "still" in act, name
    for name, act in PLAYS.items():
        assert 0 < act["still"] <= act["len"] <= 15, name

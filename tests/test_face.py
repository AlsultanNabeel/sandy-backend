"""Her face (phase nine): a card beside what she says on the robot's call (`features/face_cards`,
`brain/tools_face`), and a face for what happens, with no sound (`features/face_events`): each
event's face, one a minute with the strongest kept, never in his quiet, only to his online robots
that can hold a face. In both languages."""
from __future__ import annotations

import json

import pytest
from firmware_source import face_source
from brain_fakes import A, B, brain_db  # noqa: F401

from app.blocks import events, items
from app.brain import lang, tools, voice
from app.brain.ctx import TurnCtx
from app.features import face_cards, face_events
from app.utils.user_profiles import active_user_profile_context
from app.integrations.robot_link import Sent


@pytest.fixture
def robot(monkeypatch, brain_db):  # noqa: F811
    """One paired robot, online, with a screen and a face; records what it is sent."""
    from app.features import device_store, node_store
    from app.integrations import robot_link
    state = {"online": True, "caps": ["screen_card", "mood_hold"], "sent": []}

    def on_output(output):
        return [{"name": f"sandy_{output}", "transport": {"kind": "node", "node_id": "n1", "output": output},
                 "online": state["online"]}]

    class Client:
        def send_to_device(self, address, payload):
            state["sent"].append((address, payload))
            return Sent(True)

    monkeypatch.setattr(device_store, "devices_on_output", on_output)
    monkeypatch.setattr(node_store, "get_node", lambda node_id: {"capabilities": state["caps"]})
    monkeypatch.setattr(robot_link, "get_robot_link", lambda: Client())
    monkeypatch.setattr("app.api.voice_ws.calls.live", lambda account: False)
    monkeypatch.setenv("SANDY_FLAGS", '{"face_show": ["userA"], "face_events": ["userA"]}')
    face_events._last.clear()
    face_events._waiting.clear()
    return state


def _show(args, source="robot", profile=A, language="ar"):
    with active_user_profile_context(profile), lang.using(language), events.using_source(source):
        return tools.execute("face_show", args, TurnCtx(user_id=profile["chat_id"], source="voice"))


# ── the card ────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("args", [
    {"kind": "number", "value": "1" * 13},
    {"kind": "number", "title": "x" * 25, "value": "1"},
    {"kind": "table", "rows": [["a", "b"]] * 5},
    {"kind": "table", "rows": [["a", "b", "c"]]},
    {"kind": "list", "rows": ["a"] * 6},
    {"kind": "number", "value": "1", "colour": "red"},
    {"kind": "chart", "value": "1"},
    {"kind": "image", "image_id": "not-his"},
])
def test_the_check_refuses(robot, args):
    with active_user_profile_context(A), pytest.raises(face_cards.Refused):
        face_cards.check(args)


def test_an_arabic_card_stays_under_its_bytes(robot):
    card = face_cards.check({"kind": "table", "title": "ع" * 24, "rows": [["ع" * 16, "ع" * 16]] * 4})
    assert len(face_cards.payload(card).encode("utf-8")) <= face_cards.CARD_BYTES


def test_a_card_goes_to_his_robot_as_json(robot):
    out = _show({"kind": "number", "title": "مصاريف الشهر", "value": "2340", "unit": "₪"})
    assert out["ok"] and out["reply"] == ""
    address, body = robot["sent"][0]
    assert address == "n1/screen" and body.startswith("card:")
    assert json.loads(body[5:]) == {"kind": "number", "title": "مصاريف الشهر", "value": "2340", "unit": "₪"}


def test_an_older_board_gets_one_line(robot):
    robot["caps"] = []
    _show({"kind": "number", "title": "المجموع", "value": "2340", "unit": "₪"})
    assert robot["sent"] == [("n1/screen", "text:المجموع: 2340 ₪")]


def test_an_offline_robot_gets_nothing(robot):
    robot["online"] = False
    assert _show({"kind": "list", "rows": ["حليب", "خبز"]})["shown"] == 0


def test_only_on_the_robots_call(robot):
    assert not _show({"kind": "number", "value": "1"}, source="voice")["ok"]
    assert not _show({"kind": "number", "value": "1"}, source="chat")["ok"]
    names = lambda end_call: {d["name"] for d in voice.declarations(robot=end_call, user_id="userA")}  # noqa: E731
    assert "face_show" in names(True) and "face_show" not in names(False)
    assert "face_show" not in {t["function"]["name"] for t in tools.openai_tools("userA")}


# ── the face for what happens ───────────────────────────────────────────────

@pytest.mark.parametrize("event,mood,ms", [
    ("item_done", "proud", 4000), ("urgent", "worried", 8000), ("result", "curious", 4000),
    ("job_running", "thinking", 70000), ("job_done", "big_happy", 4000), ("job_failed", "sad", 4000)])
def test_each_event_has_its_face(robot, event, mood, ms):
    with active_user_profile_context(A):
        assert face_events.on("userA", event)
    assert robot["sent"] == [("n1/mood", f"{mood}:{ms}")]


def test_one_a_minute_and_the_strongest_waits(robot, monkeypatch):
    flushed = []
    monkeypatch.setattr(face_events.threading, "Timer",
                        lambda s, fn: type("T", (), {"start": lambda self: flushed.append(fn),
                                                     "daemon": True})())
    with active_user_profile_context(A):
        face_events.on("userA", "result")
        for e in ("item_done", "urgent", "job_running", "result"):
            face_events.on("userA", e)
        assert len(robot["sent"]) == 1 and len(flushed) == 1
        flushed[0]()
    assert robot["sent"][1] == ("n1/mood", "worried:8000")


def test_never_in_his_quiet_or_on_a_call(robot, monkeypatch):
    from app.features import notify_prefs
    monkeypatch.setattr(notify_prefs, "quiet", lambda prefs, at: True)
    with active_user_profile_context(A):
        assert not face_events.on("userA", "result")
    monkeypatch.setattr(notify_prefs, "quiet", lambda prefs, at: False)
    monkeypatch.setattr("app.api.voice_ws.calls.live", lambda account: True)
    with active_user_profile_context(A):
        assert not face_events.on("userA", "result")
    assert robot["sent"] == []


def test_a_board_that_cannot_hold_a_face_gets_none(robot):
    robot["caps"] = ["screen_card"]
    with active_user_profile_context(A):
        face_events.on("userA", "result")
    assert robot["sent"] == []


def test_off_without_the_switch(robot, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    with active_user_profile_context(A):
        assert not face_events.on("userA", "result")


def test_an_item_done_anywhere_shows_proud(robot, monkeypatch):
    monkeypatch.setattr("app.utils.thread_pool.submit_background",
                        lambda fn, *a, _label="": fn(*a))
    face_events.init_face_events(None)
    try:
        with active_user_profile_context(A):
            row = items.add("tasks", "الفاتورة")
            items.update(row, done=True)
    finally:
        events.listeners.remove(face_events._item_done)
    assert robot["sent"] == [("n1/mood", "proud:4000")]


# ── The board agrees (firmware/brain-core): what the server sends is what it draws ──

def _firmware(name: str) -> str:
    from pathlib import Path
    return (Path(__file__).resolve().parent.parent / "firmware/brain-core/main" / name).read_text("utf-8")


def test_the_board_reports_what_the_server_asks_for():
    commands = _firmware("sandy_commands.c")
    assert f'\\"{face_cards.CAPABILITY}\\"' in commands and f'\\"{face_events.CAPABILITY}\\"' in commands
    assert '"card:"' in commands and "screen_show_card(val + 5)" in commands


def test_each_event_face_is_one_the_board_knows_and_holds_long_enough():
    import re
    known = set(re.findall(r'\{"(\w+)",\s*MOOD_\w+\}', face_source()))
    cap = re.search(r"#define MOOD_HOLD_MAX_MS \((\d+) \* 60 \* 1000\)", _firmware("sandy_commands.c"))
    assert cap, "the board's longest hold moved"
    for mood, ms in face_events.EVENTS.values():
        assert mood in known
        assert ms <= int(cap.group(1)) * 60_000


def test_the_board_keeps_every_part_the_server_lets_through():
    import re
    screen = _firmware("sandy_screen.c")
    sizes = {k: int(v) for k, v in re.findall(r"#define CARD_(\w+)_B\s+\((\d+) \* 4 \+ 1\)", screen)}
    assert sizes == {"TITLE": face_cards.TITLE, "VALUE": face_cards.VALUE, "UNIT": face_cards.UNIT,
                     "CELL": face_cards.CELL * 2}
    rows = int(re.search(r"#define CARD_ROWS\s+(\d+)", screen).group(1))
    assert rows >= max(face_cards.TABLE_ROWS, face_cards.LIST_ROWS)
    assert re.search(r"#define CARD_HOLD_MS\s+15000", screen)

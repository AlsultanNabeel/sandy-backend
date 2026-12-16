"""What happened on his robot, from the chat and the call (`brain/tools_robot_events.py`).

The robot's history (`features/robot_events.py`, 16 Dec 2026) was kept but only the app could
read it, so «ليش وقف الراديو؟» or «ليش طفيتي؟» had no answer in talk. The tool reads the same
rows, in his scope only, newest first, a short page so the reply stays small.
"""
from __future__ import annotations

import json

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.brain import lang, tools
from app.brain.ctx import TurnCtx
from app.features import robot_events as RE
from app.integrations import mqtt_ingest
from app.utils.user_profiles import active_user_profile_context

MINE, THEIRS = "8421", "9001"


@pytest.fixture
def db(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(RE, "_rate", {})
    for node, uid in ((MINE, "userA"), (THEIRS, "userB")):
        brain_db["sandy_nodes"].insert_one({"node_id": node, "user_id": uid, "label": "ساندي",
                                            "outputs": [], "online": True})
    return brain_db


def event(node: str, **body) -> None:
    mqtt_ingest._handle_message(f"sandy/node/{node}/event", json.dumps(body).encode(), False)


def _run(user=A, **args):
    with active_user_profile_context(user):
        return tools.execute("robot_events", args, TurnCtx(user_id=user["chat_id"], message="x"))


def test_offered_to_every_account_in_the_chat_and_the_call():
    assert "robot_events" in {d["name"] for d in tools.declarations("userA")}
    assert "robot_events" in {t["function"]["name"] for t in tools.openai_tools("userA")}
    assert lang.say("tool_said_robot_events")


def test_she_reads_only_his_own_robots_events_newest_first(db):
    event(MINE, k="radio", why="open", up=1000)
    event(MINE, k="radio", why="dropped", d="type 1 tls 0x0 mbedtls -0x7180 errno 0", up=15000)
    event(THEIRS, k="boot", why="panic", up=10)
    out = _run()
    assert out["ok"] is True
    assert [(e["kind"], e["why"]) for e in out["events"]] == [("radio", "dropped"), ("radio", "open")]
    assert "-0x7180" in out["events"][0]["detail"]
    assert _run(B)["events"][0]["why"] == "panic"


def test_a_kind_narrows_it_and_an_unknown_kind_is_refused(db):
    event(MINE, k="boot", why="panic", up=10)
    event(MINE, k="radio", why="dropped", up=20)
    assert [e["kind"] for e in _run(kind="boot")["events"]] == ["boot"]
    assert _run(kind="dance")["ok"] is False


def test_the_page_stays_short_and_says_how_many_it_left_out(db):
    for i in range(40):
        event(MINE, k="wake", why="heard", up=i)
    out = _run(days=1)
    assert len(out["events"]) == 20 and out["more"] == 20


def test_nothing_kept_says_so(db):
    out = _run()
    assert out == {"ok": True, "events": [], "more": 0}

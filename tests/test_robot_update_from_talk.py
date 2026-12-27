"""His robot's firmware update from the chat and the call (`brain/tools_robot_update.py`).

Until 16 Dec 2026 only the app's «Check for updates» and «Update now» buttons could ask the
robot to update, and she could not tell which version it runs. The tool is the buttons' own
ask (`features/ota_check.check_now`): only his own robot, never offline, one a minute, and
nothing she says reaches the board.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.brain import tools
from app.brain.ctx import TurnCtx
from app.features import ota_check
from app.utils.user_profiles import active_user_profile_context
from app.integrations.robot_link import Sent


@pytest.fixture()
def robot(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({ota_check.FLAG: ["userA", "userB"]}))
    now = datetime.now(timezone.utc)
    brain_db["sandy_nodes"].insert_many([
        {"node_id": "8421", "user_id": "userA", "online": True, "last_seen": now,
         "firmware_version": "0.13.13"},
        {"node_id": "9999", "user_id": "userB", "online": True, "last_seen": now,
         "firmware_version": "0.13.14"},
    ])
    sent = []

    class _Publisher:
        def send_service(self, address, payload):
            sent.append((address, payload))
            return Sent(True)

    monkeypatch.setattr("app.integrations.robot_link.get_robot_link",
                        lambda: _Publisher())
    ota_check._memory.clear()
    brain_db.sent = sent
    return brain_db


def _release(db, version="0.13.14"):
    db["sandy_firmware"].insert_one({"_id": version, "version": version, "size": 1,
                                     "sha256": "00", "signature": "ab", "rollout": 100,
                                     "canary": []})


def _run(user=A, **args):
    with active_user_profile_context(user):
        return tools.execute("robot_update", args, TurnCtx(user_id=user["chat_id"], message="x"))


def test_offered_only_with_the_update_buttons_switch(monkeypatch):
    names = lambda: {d["name"] for d in tools.declarations("userA")}  # noqa: E731
    assert "robot_update" not in names()
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({ota_check.FLAG: ["userA"]}))
    assert "robot_update" in names()
    assert "robot_update" in {s["function"]["name"] for s in tools.openai_tools("userA")}


def test_status_tells_the_version_and_the_one_waiting(robot):
    assert _run(action="status") == {"ok": True, "version": "0.13.13", "online": True,
                                     "update_waiting": ""}
    _release(robot)
    assert _run(action="status")["update_waiting"] == "0.13.14"


def test_update_asks_his_own_robot_with_an_empty_payload(robot):
    _release(robot)
    r = _run(action="update")
    assert r["ok"] and r["sent"] and r["to"] == "0.13.14" and r["restarts"]
    assert robot.sent == [("8421/ota", "")]


def test_weak_signal_sends_force_and_nothing_else(robot):
    _release(robot)
    assert _run(action="update", weak_signal=True)["sent"]
    assert robot.sent == [("8421/ota", "force")]


def test_nothing_newer_sends_nothing(robot):
    r = _run(action="update")
    assert r == {"ok": True, "sent": False, "up_to_date": True, "version": "0.13.13"}
    # Account B already runs the newest; its robot is never asked either.
    _release(robot)
    assert _run(B, action="update")["up_to_date"]
    assert robot.sent == []


def test_offline_and_a_second_ask_in_the_minute_are_refused_with_her_words(robot):
    _release(robot)
    assert _run(action="update")["sent"]
    r = _run(action="update")
    assert not r["ok"] and r["error"] == "already_asked" and r["reply"]
    robot["sandy_nodes"].update_one({"node_id": "8421"}, {"$set": {"online": False}})
    ota_check._memory.clear()
    robot["sandy_ota_asks"].delete_many({})
    r = _run(action="update")
    assert not r["ok"] and r["error"] == "offline" and r["reply"]
    assert len(robot.sent) == 1


def test_no_robot_is_said(robot):
    robot["sandy_nodes"].delete_many({"user_id": "userA"})
    r = _run(action="status")
    assert not r["ok"] and r["error"] == "no_robot" and r["reply"]


def test_a_version_the_robot_gave_up_on_is_neither_promised_nor_asked_for(robot):
    _release(robot)
    robot["sandy_robot_events"].insert_one({"user_id": "userA", "node_id": "8421", "kind": "update",
                                            "why": "buried", "detail": "0.13.14"})
    status = _run(action="status")
    assert status["update_waiting"] == "" and status["gave_up_on"] == "0.13.14"
    assert "installs_by_itself" not in status
    r = _run(action="update", weak_signal=True)
    assert not r["ok"] and "0.13.14" in r["reply"] and robot.sent == []


def test_a_weak_signal_is_said_and_his_word_sends_it_anyway(robot):
    _release(robot)
    robot["sandy_nodes"].update_one({"node_id": "8421"}, {"$set": {"telemetry": {"rssi": -88}}})
    r = _run(action="update")
    assert not r["ok"] and "ضعيف" in r["reply"] and robot.sent == []
    assert _run(action="update", weak_signal=True)["ok"] and robot.sent

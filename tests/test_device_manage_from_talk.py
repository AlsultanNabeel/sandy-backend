"""Renaming a device or the robot, moving a device to a room and deleting one, from the chat and
the call (`device_manage`).

Until 20 Dec 2026 only the app's device sheet renamed a device, set its room or deleted it, and
only the robot's page renamed the robot: «سمّي اللمبة ضو الصالون» or «حطّي المروحة بغرفة
النوم» to her got nothing. A delete waits for his yes.
"""
from __future__ import annotations

import json

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.brain import tools, voice
from app.brain.ctx import TurnCtx
from app.features import device_store, node_store
from app.integrations import mqtt_ingest
from app.utils.user_profiles import active_user_profile_context

PARTS = [{"id": "ir", "kind": "ir"}, {"id": "relay1", "kind": "relay"}]


@pytest.fixture
def home(brain_db):  # noqa: F811
    for node, uid in (("8421", "userA"), ("9001", "userB")):
        brain_db["sandy_nodes"].insert_one({"node_id": node, "user_id": uid, "label": "ساندي",
                                            "outputs": [], "telemetry": {}})
        body = {"online": True, "uptime": 100, "outputs": PARTS}
        mqtt_ingest._handle_message(f"sandy/node/{node}/status", json.dumps(body).encode())
    return brain_db


def run(user=A, confirmed=False, **args):
    ctx = TurnCtx(user_id=user["chat_id"], message="x")
    ctx.confirmed = confirmed
    with active_user_profile_context(user):
        return tools.execute("device_manage", args, ctx)


def dev(name, user=A):
    with active_user_profile_context(user):
        return device_store.get_device(name)


def test_offered_in_the_chat_and_on_the_call():
    assert "device_manage" in {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert "device_manage" in {d["name"] for d in voice.declarations(True, "u1")}


def test_rename_and_room_like_the_device_sheet(home):
    assert run(action="rename", device="sandy_ir", name="ريموت المروحة")["ok"]
    assert run(action="room", device="ريموت المروحة", room="غرفة النوم")["ok"]
    d = dev("sandy_ir")
    assert d["label"] == "ريموت المروحة" and d["room"] == "غرفة النوم"


def test_the_robot_itself_is_renamed(home):
    assert run(action="rename", robot=True, name="سندس")["ok"]
    with active_user_profile_context(A):
        assert node_store.get_node("8421")["label"] == "سندس"
    with active_user_profile_context(B):
        assert node_store.get_node("9001")["label"] == "ساندي"


def test_delete_waits_for_his_yes(home):
    held = run(action="delete", device="sandy_ir")
    assert held.get("needs_confirmation") and held["summary"]
    assert dev("sandy_ir") is not None
    assert run(action="delete", device="sandy_ir", confirmed=True)["ok"]
    assert dev("sandy_ir") is None


def test_an_unknown_device_or_no_name_is_refused_with_her_words(home):
    r = run(action="rename", device="التلفزيون", name="x")
    assert not r["ok"] and r["reply"]
    r = run(action="rename", device="sandy_ir", name=" ")
    assert not r["ok"] and r["reply"]


def test_another_accounts_device_is_never_touched(home):
    run(B, action="rename", device="sandy_ir", name="تبعي")
    assert dev("sandy_ir", A)["label"] != "تبعي"


def test_her_words_about_it_are_backed_by_the_tool():
    from app.brain import honesty
    assert not honesty.unbacked("مسحت الجهاز.", ["device_manage"])
    assert not honesty.unbacked("غيّرت اسمه.", ["device_manage"])

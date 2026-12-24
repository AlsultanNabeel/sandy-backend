"""Teaching her a remote's button from the chat, the call and the robot (`brain/tools_ir.py`).

Until 20 Dec 2026 only the app's device sheet could learn an infrared button: a name, the «+»,
then ten seconds of asking the robot for the code it caught. Asked in the chat or on a call
(«علّمي زر تشغيل المروحة»), she said she had no tool for it. Now `ir_remote` arms the robot's
receiver for the named button and returns at once; the code the robot reports
inside the window is saved under that button by the server itself (`features/ir_learn`), so a
press after she has finished speaking still counts. Her face says which button she waits for and
then that it was saved (`robot_busy`). `buttons` lists what a remote knows, `forget` drops one.
"""
from __future__ import annotations

import json

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)
from robot_fakes import ir_code, says

from app.integrations.robot_link import Sent
from app.brain import tools, voice
from app.brain.ctx import TurnCtx
from app.features import device_store, ir_learn, jobs
from app.integrations import robot_link
from app.utils.user_profiles import active_user_profile_context

MINE, THEIRS = "8421", "9001"
PARTS = [{"id": "screen", "kind": "pwm"}, {"id": "ir", "kind": "ir"}]
CODE = "9000,4500,560,560,560,1690,560"


def beat(node: str) -> None:
    body = {"online": True, "uptime": 100, "outputs": PARTS, "capabilities": ["screen_busy"]}
    says(node, body)


def press(node: str, code: str = CODE) -> None:
    """The robot reports a code it caught, as `sandy_ir.c` does."""
    ir_code(node, code)


@pytest.fixture
def sent(brain_db, monkeypatch):  # noqa: F811
    out = []
    monkeypatch.setattr(robot_link.RobotLinks, "_command",
                        lambda self, address, payload: out.append((address, payload)) or Sent(True))
    # No timer threads in a test: the waiting line's end is called by hand.
    monkeypatch.setattr(ir_learn, "_later", lambda seconds, fn, *a: None)
    jobs.init_jobs(brain_db)
    for node, uid in ((MINE, "userA"), (THEIRS, "userB")):
        brain_db["sandy_nodes"].insert_one({"node_id": node, "user_id": uid, "label": "ساندي",
                                            "outputs": [], "telemetry": {}})
        with active_user_profile_context(A if uid == "userA" else B):
            beat(node)
    out.clear()
    return out


def run(user=A, confirmed=False, **args):
    with active_user_profile_context(user):
        return tools.execute("ir_remote", args, TurnCtx(user_id=user["chat_id"], message="x", confirmed=confirmed))


def busy(sent, node=MINE):
    return [json.loads(p)["lines"] for t, p in sent if t == f"{node}/busy"]


def buttons(user=A):
    with active_user_profile_context(user):
        return (device_store.get_device("sandy_ir")["meta"] or {}).get("buttons") or {}


def test_offered_in_the_chat_on_the_call_and_on_the_robots_call():
    assert "ir_remote" in {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert "ir_remote" in {d["name"] for d in voice.declarations(False, "u1")}
    assert "ir_remote" in {d["name"] for d in voice.declarations(True, "u1")}


def test_learn_arms_the_robot_and_her_face_says_which_button(sent):
    r = run(action="learn", button="تشغيل")
    assert r["ok"] and r["waiting"] and r["reply"]
    assert (f"{MINE}/ir", "learn") in sent
    assert busy(sent)[-1] == ["بستنى زر الريموت: تشغيل"]


def test_the_press_after_she_answered_is_saved_under_that_button(sent):
    run(action="learn", button="تشغيل")
    press(MINE)
    assert buttons() == {"تشغيل": CODE}
    assert busy(sent)[-1] == ["حفظت زر الريموت: تشغيل"]
    # Seen by the next look: «زبط؟» is answered from what was saved.
    r = run(action="buttons")
    assert r["ok"] and r["buttons"] == ["تشغيل"]


def test_a_press_with_nothing_armed_or_after_the_window_saves_nothing(sent, monkeypatch):
    press(MINE)
    assert buttons() == {}
    run(action="learn", button="تشغيل")
    monkeypatch.setattr(ir_learn, "_clock", lambda: 10 ** 12)
    press(MINE)
    assert buttons() == {}


def test_the_waiting_line_goes_when_the_window_ends(sent, monkeypatch):
    run(action="learn", button="تشغيل")
    monkeypatch.setattr(ir_learn, "_clock", lambda: 10 ** 12)
    ir_learn.window_over("userA", MINE)
    assert busy(sent)[-1] == []


def test_one_remote_is_meant_when_none_is_named_and_a_wrong_name_is_refused(sent):
    assert run(action="learn", button="off", device="sandy_ir")["ok"]
    r = run(action="learn", button="off", device="التلفزيون")
    assert not r["ok"] and r["reply"]


def test_no_button_name_is_refused_before_the_robot_is_armed(sent):
    r = run(action="learn", button="  ")
    assert not r["ok"] and r["reply"]
    assert (f"{MINE}/ir", "learn") not in sent


def test_forget_drops_one_button_and_keeps_the_rest(sent):
    with active_user_profile_context(A):
        device_store.learn_ir_button("sandy_ir", "on", "1,2,3")
        device_store.learn_ir_button("sandy_ir", "off", "4,5,6")
    r = run(action="forget", button="ON")
    assert r["needs_confirmation"] and buttons() == {"on": "1,2,3", "off": "4,5,6"}      # taught by hand: a yes first
    r = run(action="forget", button="ON", confirmed=True)
    assert r["ok"] and buttons() == {"off": "4,5,6"}
    r = run(action="forget", button="on")
    assert not r["ok"] and r["reply"]


def test_his_press_never_lands_on_another_accounts_remote(sent):
    run(B, action="learn", button="تشغيل")
    press(MINE)
    assert buttons(A) == {} and buttons(B) == {}
    press(THEIRS)
    assert buttons(B) == {"تشغيل": CODE} and buttons(A) == {}

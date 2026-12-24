"""A call whose line drops goes on where it was (December audit B4-03, B4-04, B4-17, B4-19):
what a tool did meanwhile is told and not done again, the device is told she is still there,
the session is kept for a device whose Wi-Fi went, and a switch that may have happened is not
sent twice."""
from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace as NS

import pytest


from test_voice_device_once import FAN, _Again, brain_db, fan  # noqa: E402,F401
from test_brain_honesty import _call  # noqa: E402
from test_voice_relay import (  # noqa: E402,F401
    _ApiError,
    _audio,
    _content,
    _Gemini,
    _handle,
    _msg,
    _Socket,
    bridge,
)

from call_source import fake_in_call

from app import db as appdb  # noqa: E402
from app.api.voice_ws import resume, session as sess, tool_rounds  # noqa: E402
from app.integrations.robot_link import Sent  # noqa: E402

DROP = _ApiError(1011, "Internal error")


class _Live(_Gemini):
    """Also keeps what it is told."""

    def __init__(self, script):
        super().__init__(script)
        self.notes = []

    async def send_client_content(self, turns, turn_complete):
        self.notes.append((turns[0].parts[0].text, turn_complete))


def _call_of(i, name, **args):
    return _msg(tool_call=NS(function_calls=[NS(id=i, name=name, args=args)]))


def _said(ws):
    return [json.loads(d)["type"] for d in ws.sent if isinstance(d, str)]


@pytest.mark.parametrize("slow, name", [(0.8, "list_add"), (0.0, "list_add")])
def test_a_tool_that_ran_as_the_line_dropped_is_told_and_not_lost(bridge, monkeypatch, slow, name):  # noqa: F811
    ran = []

    def dispatch(tool, args, *a):
        time.sleep(0.2 + slow)
        ran.append(tool)
        return {"handled": True, "ok": True, "reply": "ضفت الليمون"}
    monkeypatch.setattr(tool_rounds, "_dispatch_tool", dispatch)
    monkeypatch.setattr(sess, "_CALL_IDLE_S", 2.0)
    first = _Live([_handle("h1"), _content(input_transcription=NS(text="ضيفي ليمون")),
                   _call_of("1", name), lambda g: asyncio.sleep(0.05), DROP])
    again = _Live([lambda g: asyncio.sleep(3600)])
    bridge([first, again])
    assert ran == ["list_add"]
    [(note, reply)] = again.notes
    assert "ضفت الليمون" in note and "ضيفي ليمون" in note and reply
    assert first.answers == [] and again.answers == []


def test_the_same_switch_is_not_sent_again_after_the_drop(bridge, monkeypatch):  # noqa: F811
    ran = []

    def dispatch(tool, args, *a):
        ran.append(tool)
        return {"handled": True, "ok": True, "reply": "شغّلت المروحة"}
    monkeypatch.setattr(tool_rounds, "_dispatch_tool", dispatch)
    monkeypatch.setattr(sess, "_CALL_IDLE_S", 2.0)
    call = _call_of("1", "device_control", device="fan", action="on")
    first = _Live([_handle("h1"), _content(input_transcription=NS(text="شغّلي المروحة")), call,
                   lambda g: g.answered.wait(), DROP])
    again = _Live([_call_of("2", "device_control", device="fan", action="on"),
                   lambda g: g.answered.wait(), lambda g: asyncio.sleep(3600)])
    bridge([first, again])
    assert ran == ["device_control"]
    assert [a.response["output"] for a in again.answers] == ["شغّلت المروحة"]


def test_the_device_is_told_while_the_line_is_redialled(bridge):  # noqa: F811
    def answering(_):
        states[-1]["replying"] = True
    states = []
    real = sess._call_watchdog

    async def watch(state):
        states.append(state)
        return await real(state)
    sess._call_watchdog = watch
    try:
        ws, _, _ = bridge([_Live([_handle("h1"), lambda g: asyncio.sleep(0.05), answering,
                                  _audio(b"\x01\x00" * 100), DROP]),
                           _Live([lambda g: asyncio.sleep(3600)])])
    finally:
        sess._call_watchdog = real
    said = _said(ws)
    assert said[:3] == ["interrupted", "working", "end_turn"], said


def test_a_quiet_quick_reconnect_shows_nothing(bridge):  # noqa: F811
    ws, _, _ = bridge([_Live([_handle("h1"), DROP]), _Live([lambda g: asyncio.sleep(3600)])])
    assert _said(ws) == ["error"]


def test_a_slow_quiet_reconnect_says_she_is_working(bridge, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sess, "_QUIET_REDIAL_S", 0.05)
    monkeypatch.setattr(sess, "_RESUME_BACKOFF_S", 0.3)
    ws, _, _ = bridge([_Live([_handle("h1"), DROP]), _Live([lambda g: asyncio.sleep(3600)])])
    assert _said(ws)[:2] == ["working", "end_turn"]


def test_the_session_is_kept_while_the_call_is_still_on(bridge, monkeypatch):  # noqa: F811
    """The Wi-Fi went: the board is back on a new socket before the old one is seen closed."""
    monkeypatch.setattr(sess.calls, "HEARTBEAT_S", 0.1)
    found = []

    def look(_):
        row = appdb.get_db()["sandy_voice_resume"].find_one({"_id": "u1:8421"})
        found.append((row or {}).get("handle"))
    bridge([_Live([_handle("h1"), lambda g: asyncio.sleep(0.4), look,
                   lambda g: asyncio.sleep(3600)])], device="8421")
    assert found == ["h1"]
    # It ended as calls do: the next call is a new one.
    assert resume.take("u1", "8421") is None


def test_a_replaced_call_leaves_the_newer_ones_handle(bridge, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sess.calls, "HEARTBEAT_S", 0.1)

    async def newer(_):
        # The newer call comes once this one has kept its own handle: under load that write,
        # still in flight, landed after the newer call's and the test read h1.
        kept = appdb.get_db()["sandy_voice_resume"]
        for _ in range(500):
            if (kept.find_one({"_id": "u1:8421"}) or {}).get("handle") == "h1":
                break
            await asyncio.sleep(0.01)
        resume.keep("u1", "8421", "theirs", "m-live")
        monkeypatch.setattr(sess.calls, "still_ours", lambda *a: False)
    bridge([_Live([_handle("h1"), newer, lambda g: asyncio.sleep(3600)])], device="8421")
    assert resume.take("u1", "8421") == ("theirs", "m-live")


@pytest.mark.parametrize("why, times", [("no_answer", 1), ("offline", 2), ("refused", 2)])
def test_a_switch_that_may_have_happened_is_not_sent_again(monkeypatch, fan, why, times):  # noqa: F811
    def send(address, payload):
        fan.sent.append((address, payload))
        return Sent(False, why)
    monkeypatch.setattr(fan, "send_to_device", send)
    _call(monkeypatch, _Again([[FAN], [FAN]]))
    assert len(fan.sent) == times


def test_a_switch_that_timed_out_is_not_sent_again(monkeypatch, brain_db):  # noqa: F811
    ran = []
    fake_in_call(monkeypatch, "TOOL_TIMEOUT_S", 0.2)
    monkeypatch.setattr(tool_rounds, "_dispatch_tool", lambda *a: ran.append(a[0]) or time.sleep(0.6))
    _call(monkeypatch, _Again([[FAN], [FAN]]))
    assert ran == ["device_control"]

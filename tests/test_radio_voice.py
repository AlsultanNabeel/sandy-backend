"""The radio on /voice (phase six), on the real local server of `test_voice_ws_integration`: a
hello with ``mode: radio`` plays the station and never dials Gemini nor takes a call slot; a hello
without it is the call as it always was, before and after a radio; a station started from the
robot's own call ends the call after her reply, and «stop» there says ``want: false``."""
from __future__ import annotations

import json
import queue
import time
from types import SimpleNamespace as NS

import pytest
from test_voice_ws_integration import (  # noqa: F401
    _audio, _call, _close, _connect, _content, _hello, _msg, _next_json, _tone, _wait, server,
)

from app.api.voice_ws import _config, calls, playback, radio_relay, session as sess
from app.features import radio_store as R
from app.utils.user_profiles import active_user_profile_context

import simple_websocket
CHUNK = b"\x02\x00" * 960


class _Feeder:
    def __init__(self, url):
        self.q, self.failed, self.ended, self.cpu_s = queue.Queue(), "", False, 0.0

    def dead(self, now):
        while self.q.qsize() < 20:
            self.q.put(CHUNK)
        return False

    def close(self):
        pass


@pytest.fixture
def radio(server, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"radio": ["u1"]}')
    monkeypatch.setattr(radio_relay, "_Feeder", _Feeder)
    monkeypatch.setattr(radio_relay, "POLL_S", 0.05)
    monkeypatch.setattr("app.brain.stm.recent_turns_for_user", lambda uid, limit=6: [])
    with active_user_profile_context({"chat_id": "u1"}):
        R.start({"uuid": "s1", "name": "One", "url": "https://one.example/", "backups": []}, R.ROBOT,
                node_id="8421")
    return server


def _radio_hello(device="8421"):
    return {**_hello(device), "mode": "radio"}


def _stop():
    with active_user_profile_context({"chat_id": "u1"}):
        R.stop()


def test_a_radio_hello_never_opens_gemini_nor_takes_a_call_slot(radio):
    free = calls.slots._value
    ws = _connect(radio, _radio_hello())
    assert _next_json(ws)["type"] == "auth_ok"
    assert _next_json(ws) == {"type": "radio", "gain": R.GAIN_DEFAULT}
    got = ws.receive(timeout=3)
    assert isinstance(got, bytes) and got == CHUNK
    assert calls.slots._value == free and not radio.gemini.connects
    assert not radio.db[calls._COLL].count_documents({}), "no call lease"
    _stop()
    assert _next_json(ws) == {"type": "radio_end", "why": "stopped"}
    _close(ws)


def test_a_hello_without_mode_takes_the_old_path_untouched(radio):
    ws = _call(radio)
    assert radio.gemini.connects == ["fake-live"]
    _close(ws)


def test_a_call_after_radio_is_the_old_call(radio):
    ws = _connect(radio, _radio_hello())
    assert _next_json(ws)["type"] == "auth_ok"
    assert isinstance(ws.receive(timeout=3), (bytes, str))
    _close(ws)
    # The same board's next socket, no mode: the call, its audio both ways, as before.
    call = _call(radio)
    for _ in range(8):
        call.send(b"\x05\x00" * 640)
    for _ in range(25):
        call.send(_tone())
    assert _wait(lambda: len(radio.gemini.audio_in) > 10), "his voice never reached Gemini"
    chunks = [bytes([i, 0]) * 480 for i in range(1, 6)]
    radio.gemini.push(*[_audio(c) for c in chunks], _content(turn_complete=True))
    got = []
    end = time.monotonic() + 5
    while len(got) < len(chunks) and time.monotonic() < end:
        frame = call.receive(timeout=0.5)
        if isinstance(frame, bytes):
            got.append(frame)
    assert got == chunks
    _close(call)


def _tool_says(monkeypatch, action):
    radio = {"action": action, "where": "robot", "rev": 2, "station": {"name": "One", "url": "u"}}
    monkeypatch.setattr(sess, "_dispatch_tool", lambda *a: {"ok": True, "reply": "done", "radio": radio})


def _frames_until(ws, kind, timeout=4.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = ws.receive(timeout=0.3)
        if isinstance(got, str) and json.loads(got).get("type") == kind:
            return json.loads(got)
    raise AssertionError(f"no {kind} frame")


def test_the_robot_call_ends_after_her_reply_when_radio_starts(radio, monkeypatch):
    _tool_says(monkeypatch, "play")
    ws = _call(radio)
    radio.gemini.push(_msg(tool_call=NS(function_calls=[NS(id="t1", name="radio_play", args={})])))
    assert _frames_until(ws, "radio") == {"type": "radio", "want": True}
    assert _wait(lambda: radio.gemini.tool_answers, 3)
    radio.gemini.push(_audio(b"\x01\x00" * 480), _content(turn_complete=True))
    closed = False
    end = time.monotonic() + 6
    while time.monotonic() < end and not closed:
        try:
            ws.receive(timeout=0.3)
        except simple_websocket.ConnectionClosed:
            closed = True
    assert closed, "the call stayed open after her reply"


def test_stop_in_a_robot_call_sends_want_false(radio, monkeypatch):
    _tool_says(monkeypatch, "stop")
    ws = _call(radio)
    radio.gemini.push(_msg(tool_call=NS(function_calls=[NS(id="t1", name="radio_control", args={})])))
    assert _frames_until(ws, "radio") == {"type": "radio", "want": False}
    _close(ws)


def test_the_apps_call_hands_the_player_the_change(radio, monkeypatch):
    radio_change = {"action": "play", "where": "phone", "rev": 3, "station": {"name": "One", "url": "u"}}
    for reader in (playback, sess):
        monkeypatch.setattr(reader, "get_voice_channel", lambda: _config._APP_CHANNEL)
    monkeypatch.setattr(sess, "_dispatch_tool", lambda *a: {"ok": True, "reply": "ok", "radio": radio_change})
    ws = _call(radio)
    radio.gemini.push(_msg(tool_call=NS(function_calls=[NS(id="t1", name="radio_play", args={})])))
    assert _frames_until(ws, "radio") == {"type": "radio", **radio_change}
    _close(ws)

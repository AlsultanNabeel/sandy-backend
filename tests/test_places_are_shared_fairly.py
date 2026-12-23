"""No one takes every place: robots nobody paired have their own few (B4-07), one enrolment an
account and never for good (B4-08), and a dead socket is noticed and replaced (B4-06)."""
from __future__ import annotations

import json
import threading
import time

from brain_fakes import brain_db  # noqa: F401
from test_control_link import Robot, _until, paired, server  # noqa: F401

from app.api import control_ws
from app.api.voice_ws import calls, radio_relay, session


def test_robots_nobody_paired_never_take_his_robots_places(paired, monkeypatch):  # noqa: F811
    monkeypatch.setattr(control_ws, "slots", threading.BoundedSemaphore(1))
    monkeypatch.setattr(control_ws, "limited_slots", threading.BoundedSemaphore(2), raising=False)
    _, connect = paired
    strangers = [Robot(node_id=f"stranger{i}") for i in range(4)]
    assert _until(lambda: all(len(r.got) >= 1 for r in strangers))
    time.sleep(0.2)
    refused = [r for r in strangers if {"type": "error", "msg": "server_busy"} in r.got]
    his = connect()
    assert his.types()[0] == "auth_ok" and {"type": "error", "msg": "server_busy"} not in his.got
    assert len(refused) == 2
    for r in strangers:
        r.leave()


def test_a_robot_nobody_paired_gives_its_turn_up(server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(control_ws, "LIMITED_S", 0.1, raising=False)
    r = Robot(node_id="stranger")
    assert _until(lambda: "renew" in r.types()), r.got
    r.thread.join(2)
    assert not r.thread.is_alive()


class Quiet:
    """A caller that says nothing and never leaves."""

    def __init__(self):
        self.sent = []

    def receive(self, timeout=None):
        time.sleep(min(timeout or 0, 0.02))
        return "{}"

    def send(self, data):
        self.sent.append(json.loads(data))


def test_an_enrolment_ends_in_its_time_and_an_account_has_one(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(session, "_authenticate", lambda ws, remote: True)
    monkeypatch.setattr(session, "_stm_chat_id", lambda: "userA")
    monkeypatch.setattr(session, "_ENROLL_MAX_S", 0.5, raising=False)
    free = calls.slots._value
    first = threading.Thread(target=session._voice_enroll, args=(Quiet(),), daemon=True)
    first.start()
    assert _until(lambda: calls.slots._value == free - 1)
    second = Quiet()
    session._voice_enroll(second)
    assert second.sent == [{"type": "error", "msg": "server_busy"}]
    first.join(3)
    assert not first.is_alive() and calls.slots._value == free
    again = Quiet()
    session._voice_enroll(again)          # its place is free again
    assert {"type": "error", "msg": "server_busy"} not in again.sent


def test_sockets_are_asked_for_a_sign_of_life():
    from flask import Flask
    app = Flask("x")
    session.register_voice_ws(app)
    assert 10 <= app.config["SOCK_SERVER_OPTIONS"]["ping_interval"] <= 60


def test_a_robots_new_radio_socket_ends_the_one_before(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(radio_relay.R, "offered", lambda uid: True)
    lines = []

    class Relay:
        def __init__(self, send, uid, dev, is_open):
            self.is_open, self.t0, self.bytes_out, self.switches = is_open, 0, 0, 0
            self.clock = time.monotonic

        def run(self):
            lines.append(self)
            while self.is_open():
                time.sleep(0.01)
            return "gone"

        def trace(self, why):
            pass
    monkeypatch.setattr(radio_relay, "Relay", Relay)

    class WS:
        connected = True

        def send(self, f):
            pass
    old, new, free = WS(), WS(), radio_relay.slots._value
    threads = [threading.Thread(target=radio_relay.serve, args=(ws, "here", "userA", "n1"), daemon=True) for ws in (old, new)]
    threads[0].start()
    assert _until(lambda: len(lines) == 1)
    threads[1].start()
    threads[0].join(2)
    assert not threads[0].is_alive() and threads[1].is_alive()
    new.connected = False
    threads[1].join(2)
    assert radio_relay.slots._value == free and not threads[1].is_alive()

"""The robot's radio stream (phase six, `voice_ws/radio_relay`): a dead station moves to the next
by itself with its short sentence, all dead says so and ends, the sleep timer ends it within two
seconds, four quiet hours end it, a deploy ends it with `restart`, and it leaves one background
trace row with its fee. The stations are fakes; nothing leaves this machine."""
from __future__ import annotations

import contextvars
import json
import queue
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.api.voice_ws import radio_relay as RR
from app.features import radio_store as R
from app.utils.user_profiles import active_user_profile_context

CHUNK = b"\x01\x00" * 960


class FakeFeeder:
    """A station: a link with «dead» in it never plays, any other plays for ever."""

    opened: list = []

    def __init__(self, url):
        FakeFeeder.opened.append(url)
        self.url, self.q, self.cpu_s = url, queue.Queue(), 0.0
        self.failed = "refused" if "dead" in url else ""
        self.ended = bool(self.failed)
        if not self.failed:
            for _ in range(50):
                self.q.put(CHUNK)

    def dead(self, now):
        if self.failed == "killed":
            return True
        if not self.failed and self.q.qsize() < 10:
            for _ in range(50):
                self.q.put(CHUNK)
        return self.q.empty() and bool(self.failed)

    def close(self):
        pass


@pytest.fixture
def radio(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"radio": ["userA"]}')
    R.init_radio_store(brain_db)
    FakeFeeder.opened = []
    monkeypatch.setattr(RR, "_Feeder", FakeFeeder)
    monkeypatch.setattr(RR, "POLL_S", 0.05)
    monkeypatch.setattr(RR, "AHEAD_S", 0.2)
    monkeypatch.setattr("app.brain.stm.recent_turns_for_user", lambda uid, limit=6: [])
    return brain_db


def _station(uuid="s0", url="https://ok/0", mood="news", backups=()):
    return {"uuid": uuid, "name": uuid, "url": url, "backups": list(backups), "mood": mood}


def _start(station, node="n1"):
    with active_user_profile_context(A):
        return R.start(station, R.ROBOT, node_id=node)


class Board:
    def __init__(self):
        self.frames, self.said = [], []

    def send(self, frame):
        self.frames.append(frame)

    def phrase(self, key, language):
        self.said.append(key)
        return [CHUNK]

    def json(self):
        return [json.loads(f) for f in self.frames if isinstance(f, str)]


def _relay(board, device="n1", **kw):
    with active_user_profile_context(A):
        return RR.Relay(board.send, "userA", device, phrase=board.phrase, **kw)


def _run_in_thread(relay):
    out = {}
    ctx = contextvars.copy_context()

    def go():
        with active_user_profile_context(A):
            out["why"] = relay.run()
    t = threading.Thread(target=lambda: ctx.run(go), daemon=True)
    t.start()
    return t, out


def _wait(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_nothing_asked_for_this_robot_ends_at_once(radio):
    board = Board()
    with active_user_profile_context(A):
        assert _relay(board).run() == "nothing"
    _start(_station(), node="other")
    with active_user_profile_context(A):
        assert _relay(board).run() == "nothing"
    assert board.json()[-1] == {"type": "radio_end", "why": "nothing"}


def test_a_dead_stream_moves_to_the_next_by_itself(radio, monkeypatch):
    for n in range(10):
        nxt = _station(uuid=f"alive{n}", url=f"https://ok/{n}")
        monkeypatch.setattr(R, "mood_stations", lambda mood, language, nxt=nxt: [nxt])
        _start(_station(uuid=f"gone{n}", url=f"https://dead/{n}", backups=[f"https://dead/b{n}"]))
        board = Board()
        relay = _relay(board)
        t, out = _run_in_thread(relay)
        assert _wait(lambda: relay.station.get("uuid") == nxt["uuid"]), f"run {n} never moved on"
        with active_user_profile_context(A):
            assert R.playing()["station"]["uuid"] == nxt["uuid"]
            R.stop()
        t.join(5)
        assert out["why"] == "stopped" and board.said == ["radio_switched"] and relay.switches == 1
        assert f"https://dead/b{n}" in FakeFeeder.opened, "its backup is tried first"
        assert any(isinstance(f, bytes) for f in board.frames)


def test_all_dead_says_so_and_ends(radio, monkeypatch):
    monkeypatch.setattr(R, "mood_stations", lambda mood, language: [_station(uuid="x", url="https://dead/x")])
    _start(_station(url="https://dead/0"))
    board = Board()
    relay = _relay(board)
    with active_user_profile_context(A):
        assert relay.run() == "dead"
    assert board.said == ["radio_switched", "radio_all_dead"]
    assert board.json()[-1] == {"type": "radio_end", "why": "dead"}
    with active_user_profile_context(A):
        assert R.playing() is None


def test_sleep_ends_the_robot_stream_within_two_seconds(radio):
    _start(_station())
    at = datetime.now(timezone.utc) + timedelta(seconds=1)
    with active_user_profile_context(A):
        R.change(stop_at=at)
    board = Board()
    relay = _relay(board)
    t, out = _run_in_thread(relay)
    t.join(6)
    late = (datetime.now(timezone.utc) - at).total_seconds()
    assert out["why"] == "sleep" and late < 2.0
    assert board.json()[-1] == {"type": "radio_end", "why": "sleep"}
    with active_user_profile_context(A):
        assert R.playing() is None, "stopped, so the robot does not open it again after a call"


def test_four_quiet_hours_end_it_and_a_turn_resets_them(radio, monkeypatch):
    _start(_station())
    long_ago = datetime.now(timezone.utc) - timedelta(hours=5)
    radio[R.COLLECTION].update_one({"user_id": "userA"}, {"$set": {"last_talk_at": long_ago,
                                                                   "now.started_at": long_ago}})
    board = Board()
    relay = _relay(board)
    monkeypatch.setattr("app.brain.stm.recent_turns_for_user", lambda uid, limit=6: [
        {"role": "user", "timestamp": datetime.now(timezone.utc).isoformat()}])
    with active_user_profile_context(A):
        assert not relay._quiet_too_long(), "a turn of his an hour ago resets the four hours"
    monkeypatch.setattr("app.brain.stm.recent_turns_for_user", lambda uid, limit=6: [])
    monkeypatch.setattr(RR, "QUIET_EVERY_S", 0.05)
    t, out = _run_in_thread(relay)
    t.join(5)
    assert out["why"] == "limit"
    with active_user_profile_context(A):
        assert R.playing() is None


def test_the_volume_and_a_new_station_reach_the_robot(radio):
    _start(_station())
    board = Board()
    relay = _relay(board)
    t, out = _run_in_thread(relay)
    assert _wait(lambda: relay.feeder is not None)
    with active_user_profile_context(A):
        R.change(gain=80)
    assert _wait(lambda: {"type": "radio", "gain": 80} in board.json())
    with active_user_profile_context(A):
        R.change(station=_station(uuid="s9", url="https://ok/9"))
    assert _wait(lambda: relay.station.get("uuid") == "s9")
    with active_user_profile_context(A):
        R.stop()
    t.join(5)
    assert out["why"] == "stopped"


def test_shutdown_sends_radio_end_restart(radio):
    _start(_station())
    board = Board()
    relay = _relay(board)
    t, out = _run_in_thread(relay)
    assert _wait(lambda: relay.bytes_out > 0)
    RR.STOPPING.set()
    try:
        t.join(5)
    finally:
        RR.STOPPING.clear()
    assert out["why"] == "restart" and board.json()[-1] == {"type": "radio_end", "why": "restart"}


def test_a_radio_session_leaves_one_background_trace_row_with_its_fee(radio, monkeypatch):
    from app.features import pricing
    monkeypatch.setitem(pricing.FEES, "radio_hour", 3.6)
    _start(_station())
    board = Board()
    clock = iter([0.0])
    relay = _relay(board, clock=lambda: next(clock, 3600.0))
    relay.station = _station()
    relay.bytes_out = 1234
    relay.trace("stopped")
    rows = list(radio["sandy_traces"].find({}))
    assert len(rows) == 1 and rows[0]["routed_by"] == "radio"
    assert [t["name"] for t in rows[0]["tools"]] == ["radio_stream"]
    assert rows[0]["cost_usd"] == pytest.approx(3.6, rel=0.01)


def test_the_switch_off_or_an_unpaired_robot_gets_nothing(radio, monkeypatch):
    class WS:
        connected = True

        def __init__(self):
            self.sent = []

        def send(self, f):
            self.sent.append(json.loads(f))
    ws = WS()
    RR.serve(ws, "here", "", "n1")
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    RR.serve(ws, "here", "userA", "n1")
    assert ws.sent == [{"type": "radio_end", "why": "nothing"}] * 2


def test_the_radio_slots_are_its_own_and_full_says_busy(radio, monkeypatch):
    from app.api.voice_ws import calls
    monkeypatch.setattr(RR, "slots", threading.BoundedSemaphore(1))
    RR.slots.acquire()

    class WS:
        connected = True
        sent: list = []

        def send(self, f):
            self.sent.append(json.loads(f))
    free_calls = calls.slots._value
    RR.serve(WS(), "here", "userA", "n1")
    assert WS.sent == [{"type": "radio_end", "why": "busy"}] and calls.slots._value == free_calls


def test_an_error_in_the_loop_still_closes_the_stations_feeder(radio, monkeypatch):
    """A database error, or one sending to the robot, ends the run, never with the station left open."""
    from pymongo.errors import PyMongoError
    closed = []
    monkeypatch.setattr(FakeFeeder, "close", lambda self: closed.append(self.url))

    def broken(self):
        raise PyMongoError("the database is gone")
    monkeypatch.setattr(RR.Relay, "_poll", broken)
    _start(_station())
    relay = _relay(Board())
    with active_user_profile_context(A), pytest.raises(PyMongoError):
        relay.run()
    assert closed == ["https://ok/0"]


def test_a_gap_is_not_made_up_for_in_one_burst(radio, monkeypatch):
    """After a station that stalled half a minute, a new one's burst was sent as fast as it came
    until the half minute was made up; the robot holds ten seconds and drops the rest."""
    monkeypatch.setattr(RR, "AHEAD_S", 6.0)
    now = [0.0]
    relay = _relay(Board(), clock=lambda: now[0])
    second = b"\0\0" * (RR.radio_stream.BYTES_PER_S // 2)
    relay._audio(second)
    now[0] = 30.0
    sent = 0
    while relay._ahead() < RR.AHEAD_S and sent < 60:
        relay._audio(second)
        sent += 1
    assert sent == RR.AHEAD_S

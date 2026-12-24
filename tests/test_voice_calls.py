"""One voice call per account across workers, a few per process (`voice_ws.calls`)."""
from __future__ import annotations

import asyncio
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import mongomock
import pytest

from call_source import fake_in_call

from app import db as appdb
from app.api.voice_ws import calls, handshake, memory, routes, session as sess


@pytest.fixture
def db():
    d = mongomock.MongoClient().db
    appdb.configure(d)
    yield d
    appdb.reset()


def test_another_device_of_the_account_waits_for_the_live_call(db):
    robot = calls.claim("u1", "8421")
    assert robot
    assert calls.claim("u1", "app") is None, "two calls each spending the whole day's minutes"
    assert calls.claim("u2", "app"), "another account was refused"


def test_the_same_device_calling_again_replaces_its_old_call(db):
    old = calls.claim("u1", "8421")
    new = calls.claim("u1", "8421")
    assert new and new != old
    assert not calls.still_ours("u1", old, "8421"), "the old call would never end"
    assert calls.still_ours("u1", new, "8421")
    calls.release("u1", old)                      # the old call ending late
    assert calls.claim("u1", "app") is None, "the old call freed the new one's claim"
    calls.release("u1", new)
    assert calls.claim("u1", "app")


def test_a_worker_that_died_holding_a_call_frees_it_when_the_lease_runs_out(db):
    calls.claim("u1", "8421")
    db[calls._COLL].update_one({"_id": "u1"}, {"$set": {
        "until": datetime.now(timezone.utc) - timedelta(seconds=1)}})
    assert calls.claim("u1", "app")
    idx = db[calls._COLL].index_information()
    assert any("expireAfterSeconds" in v for v in idx.values())


def test_a_call_whose_claim_never_landed_or_lapsed_takes_it_back(db):
    # The claim write failed (a database blip) or renewals failed past the lease and the
    # TTL removed the doc: nobody else holds the account, so the call keeps going.
    tok = calls.claim("u1", "8421")
    db[calls._COLL].delete_many({})
    assert calls.still_ours("u1", tok, "8421"), "a lost claim ended the call as call_replaced"
    doc = db[calls._COLL].find_one({"_id": "u1"})
    assert doc["token"] == tok and doc["device"] == "8421"
    assert calls.claim("u1", "app") is None, "the re-taken claim did not hold"


def test_a_lapsed_claim_another_call_took_is_not_taken_back(db):
    tok = calls.claim("u1", "8421")
    db[calls._COLL].delete_many({})
    assert calls.claim("u1", "app")
    assert not calls.still_ours("u1", tok, "8421")


def test_no_database_is_no_lock():
    appdb.reset()
    assert calls.claim("u1", "8421") and calls.claim("u1", "app")


# ── In a real call ──

class _Socket:
    environ: dict = {}

    def __init__(self, reads=None):
        self.sent = []
        self.reads = 0
        self.limit = reads

    def receive(self, timeout=None):
        self.reads += 1
        if self.limit is not None and self.reads > self.limit:
            raise ConnectionError("closed")
        time.sleep(0.04)
        return b"\x00\x00" * 640

    def send(self, data):
        self.sent.append(data)

    def errors(self):
        return [json.loads(d).get("msg") for d in self.sent
                if isinstance(d, str) and '"error"' in d]


class _Gemini:
    async def send_realtime_input(self, **kw):
        return None

    async def receive(self):
        await asyncio.sleep(3600)
        yield None


class _Manager:
    async def __aexit__(self, *a):
        return None


@pytest.fixture
def live(db, monkeypatch):
    monkeypatch.setattr("app.config.GEMINI_API_KEY", "test-key", raising=False)
    for name, fake in (("_build_cached_instruction", lambda who, channel=None: "x"),
                       ("resolve_speaker_label", lambda who: ""),
                       ("load_recent_turns", lambda who: []),
                       ("speaker_gate", lambda who, channel: False),
                       ("session_context_for", lambda *a: ""),
                       ("remember_live_model", lambda name: None),
                       ("voice_seconds_left", lambda who: 3600.0),
                       ("add_voice_seconds", lambda who, s: None)):
        fake_in_call(monkeypatch, name, fake)
    opened = []

    async def _open(client, config, only=""):
        opened.append(1)
        return _Manager(), _Gemini(), "fake-live", None
    monkeypatch.setattr(sess, "_open_live_session", _open)

    def call(ws, device, within=10):
        async def main():
            memory.set_voice_identity("u1")
            handshake._device_var.set(device)
            await asyncio.wait_for(sess._live_session(ws, "test"), within)
        asyncio.run(main())
    call.opened = opened
    yield call
    memory.set_voice_identity("")


def test_a_second_device_is_refused_and_the_claim_goes_when_the_call_ends(live, db):
    calls.claim("u1", "8421")                        # the robot's call, on the other worker
    ws = _Socket()
    live(ws, "app")
    assert ws.errors() == ["call_busy"] and not live.opened, "a second paid call opened"

    db[calls._COLL].delete_many({})
    hung_up = _Socket(reads=5)
    live(hung_up, "8421")
    assert live.opened and db[calls._COLL].count_documents({}) == 0, "the claim outlived the call"


def test_the_old_call_ends_when_its_device_calls_again(live, monkeypatch):
    monkeypatch.setattr(calls, "HEARTBEAT_S", 0.1)
    monkeypatch.setattr(sess, "_CALL_IDLE_S", 30.0)
    old = _Socket()
    t = threading.Thread(target=live, args=(old, "8421"))
    t.start()
    time.sleep(0.5)
    calls.claim("u1", "8421")                        # the board reconnected elsewhere
    t.join(5)
    assert not t.is_alive() and old.errors() == ["call_replaced"]


@pytest.mark.parametrize("route, work", [("_voice_stream", "_live_session"),
                                         ("_voice_enroll", "_enroll_session")])
def test_a_worker_at_its_limit_refuses_after_the_handshake(monkeypatch, route, work):
    monkeypatch.setattr(calls, "slots", threading.BoundedSemaphore(1))
    monkeypatch.setattr(routes, "_authenticate", lambda ws, remote: True)
    ran = []
    monkeypatch.setattr(routes, work, lambda *a: ran.append(1))
    calls.slots.acquire()
    ws = _Socket()
    getattr(routes, route)(ws)
    assert ws.errors() == ["server_busy"] and not ran
    calls.slots.release()
    assert calls.slots.acquire(blocking=False), "the refusal took a slot"


@pytest.mark.parametrize("route, work", [("_voice_stream", "_live_session"),
                                         ("_voice_enroll", "_enroll_session")])
def test_a_socket_still_saying_hello_holds_no_call_slot(monkeypatch, route, work):
    """A silent socket waits up to 5 s for its hello: holding a slot meant a few of them
    filled the worker."""
    monkeypatch.setattr(calls, "slots", threading.BoundedSemaphore(1))
    free_during_hello = []

    def _hello(ws, remote):
        got = calls.slots.acquire(blocking=False)
        free_during_hello.append(got)
        if got:
            calls.slots.release()
        return False
    monkeypatch.setattr(routes, "_authenticate", _hello)
    getattr(routes, route)(_Socket())
    assert free_during_hello == [True]
    assert calls.slots.acquire(blocking=False), "a refused handshake kept its slot"


def test_replaced_reads_whether_another_call_holds_the_claim(db):
    mine = calls.claim("u1", "8421")
    assert not calls.replaced("u1", mine)
    newer = calls.claim("u1", "8421")
    assert calls.replaced("u1", mine) and not calls.replaced("u1", newer)
    db[calls._COLL].delete_many({})
    assert not calls.replaced("u1", mine), "no claim at all is not a replacement"


def test_the_old_call_on_the_other_worker_ends_within_a_second_or_so(live, db, monkeypatch):
    """Its heartbeat is ten seconds; the board's new call cannot take the session up until the
    old one lets it go, so the old one reads the claim each second."""
    monkeypatch.setattr(sess, "_CALL_IDLE_S", 30.0)
    old = _Socket()
    t = threading.Thread(target=live, args=(old, "8421"))
    t.start()
    time.sleep(0.5)
    # The other worker took the claim: nothing of this process's memory, only the database.
    db[calls._COLL].update_one({"_id": "u1"}, {"$set": {"token": "the-other-workers"}})
    began = time.monotonic()
    t.join(5)
    assert not t.is_alive() and old.errors() == ["call_replaced"]
    assert time.monotonic() - began < 3, "the old call waited for its heartbeat"

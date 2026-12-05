"""The voice handshake's hardening: one way in for a board (its signed hello), each
hello used once, and a paired board off the shared key once its window has closed."""
import hashlib
import hmac
import json
import time

import mongomock
import pytest

from app import db as appdb
from app.api.voice_ws import session as sess

SHARED = b"shared-test-key"


class _WS:
    def __init__(self, hello, environ=None):
        self._hello = hello if isinstance(hello, str) else json.dumps(hello)
        self.sent = []
        self.environ = environ or {}

    def receive(self, timeout=None):
        return self._hello

    def send(self, data):
        self.sent.append(json.loads(data) if data.startswith("{") else data)


_last_ts = [0]


def _hello(device_id, key, kv=None, ts=None):
    if ts is None:
        # A fresh ts each time: the same hello twice is a replay.
        ts = _last_ts[0] = max(int(time.time() * 1000), _last_ts[0] + 1)
    msg = {"type": "hello", "device_id": device_id, "ts": ts,
           "hmac": hmac.new(key, f"{device_id}{ts}".encode(), hashlib.sha256).hexdigest()}
    if kv:
        msg["kv"] = kv
    return msg


@pytest.fixture
def db(monkeypatch):
    d = mongomock.MongoClient().db
    appdb.configure(d)
    monkeypatch.setattr(sess, "_HMAC_KEY", SHARED)
    monkeypatch.setattr(sess, "set_voice_identity", lambda *_: None)
    monkeypatch.setattr(sess, "set_voice_channel", lambda *_: None)
    yield d
    appdb.reset()


def _auth(hello, environ=None):
    ws = _WS(hello, environ)
    return sess._authenticate(ws, "test"), (ws.sent[-1] if ws.sent else None)


def test_a_plain_text_secret_is_no_way_in(db, monkeypatch):
    monkeypatch.setenv("ROBOT_WS_SECRET", "letmein")
    ok, reply = _auth("letmein")
    assert not ok and reply == {"type": "error", "msg": "bad_handshake"}


def test_no_device_key_means_closed_even_with_the_old_open_flag(db, monkeypatch):
    monkeypatch.setattr(sess, "_HMAC_KEY", b"")
    monkeypatch.setenv("SANDY_WS_ALLOW_OPEN", "1")
    ok, reply = _auth(_hello("7001", SHARED))
    assert not ok and reply["msg"] == "auth_not_configured"


def test_the_logged_address_is_the_caller_not_heroku_s_router():
    ws = _WS("", {"REMOTE_ADDR": "10.1.2.3",
                  "HTTP_X_FORWARDED_FOR": "6.6.6.6, 203.0.113.9"})
    assert sess._client_addr(ws) == "203.0.113.9", "a client-written first entry was trusted"
    assert sess._client_addr(_WS("", {"REMOTE_ADDR": "10.1.2.3"})) == "10.1.2.3"
    assert sess._client_addr(_WS("")) == "?"


@pytest.fixture
def paired(db):
    db["sandy_nodes"].insert_one({"node_id": "8421", "user_id": "owner-1"})
    return db


def test_a_paired_board_that_never_took_its_key_is_told_to_re_key(paired, monkeypatch):
    """Paired before keys existed (no window ever), or its window closed unconfirmed: the
    shared key alone must not keep speaking for it, nor collect its broker login."""
    from app.features import broker_creds
    monkeypatch.setattr(broker_creds, "creds_for_device",
                        lambda _d: {"user": "u", "pass": "p"})
    ok, reply = _auth(_hello("8421", SHARED))
    assert not ok and reply == {"type": "error", "msg": "rekey_needed"}


def test_the_owner_re_keys_his_board_and_it_enrols_again(paired):
    from app.features.device_keys import get_key, reopen_enrolment
    assert reopen_enrolment("owner-1", "8421")
    ok, reply = _auth(_hello("8421", SHARED))
    assert ok and reply.get("device_key")
    own = bytes.fromhex(reply["device_key"])
    ok, _ = _auth(_hello("8421", own, kv=2))
    assert ok and get_key("8421")["state"] == "confirmed"

    # Its settings store was erased: the confirmed key is gone on the board. Re-keyed again.
    assert reopen_enrolment("owner-1", "8421")
    ok, reply = _auth(_hello("8421", own, kv=2))
    assert not ok and reply["msg"] == "key_unknown"
    ok, reply = _auth(_hello("8421", SHARED))
    assert ok and reply.get("device_key") and bytes.fromhex(reply["device_key"]) != own


def test_only_the_board_s_own_account_can_re_key_it(paired):
    from app.features.device_keys import reopen_enrolment
    assert not reopen_enrolment("someone-else", "8421")
    assert not reopen_enrolment("owner-1", "9999")
    assert not reopen_enrolment("", "8421")
    ok, reply = _auth(_hello("8421", SHARED))
    assert not ok and reply["msg"] == "rekey_needed"


def test_an_unpaired_board_still_gets_in_on_the_shared_key(db):
    ok, reply = _auth(_hello("5555", SHARED))
    assert ok and reply == {"type": "auth_ok"}


def test_the_same_signed_hello_is_let_in_once(db):
    """Another worker shares the database, not this process: the record is in Mongo."""
    hello = _hello("5555", SHARED)
    ok, _ = _auth(hello)
    assert ok
    ok, reply = _auth(hello)
    assert not ok and reply["msg"] == "replay", "a recorded hello opened a second call"
    ok, _ = _auth(_hello("5555", SHARED, ts=hello["ts"] + 1))
    assert ok, "a fresh hello from the same board was refused"
    idx = db[sess._HELLOS].index_information()
    assert any(v.get("expireAfterSeconds") for v in idx.values()), "kept for ever"


def test_a_stale_hello_is_still_a_clock_refusal(db):
    ok, reply = _auth(_hello("5555", SHARED, ts=int(time.time() * 1000) - 60_000))
    assert not ok and reply["msg"] == "replay"

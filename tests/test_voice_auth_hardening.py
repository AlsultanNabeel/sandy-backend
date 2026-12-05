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


def _hello(device_id, key, kv=None, ts=None):
    ts = int(time.time() * 1000) if ts is None else ts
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

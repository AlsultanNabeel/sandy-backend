"""Calls out that used to have a timeout for each wait only: a push, an email, and the walk that
opens the voice model. Each ends in its whole time, on a line that sends a byte now and then."""
from __future__ import annotations

import asyncio
import contextlib
import smtplib
import socket
import threading
import time

import pytest
from google.genai import types as _genai_types  # noqa: F401  its first import is not the line's time

from weak_net import Hung, timed, weak_server

from app.notify import mail
from app.services import apns

LIMIT = 1.0
SLACK = 1.5


# ── a push ──

def test_a_push_on_a_trickle_ends_in_its_whole_time(monkeypatch):
    with weak_server() as base:
        monkeypatch.setattr(apns, "_PROD_HOST", base + "/trickle")
        monkeypatch.setattr(apns, "is_configured", lambda: True)
        monkeypatch.setattr(apns, "_provider_token", lambda: "t")
        monkeypatch.setattr(apns, "_client", None)
        monkeypatch.setattr(apns, "TOTAL_S", LIMIT)
        out, took = timed(apns.send, "tok", "hi", "there")
    monkeypatch.setattr(apns, "_client", None)
    assert took < LIMIT + SLACK, f"the push took {took:.1f} s"
    assert out == (False, "transport_error"), out


# ── an email ──

@contextlib.contextmanager
def _smtp_server(script):
    """A mail server on this computer that runs ``script(conn)`` for each line opened."""
    over = threading.Event()
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen()

    def serve():
        conn, _ = srv.accept()
        with conn:
            try:
                script(conn, over)
            except OSError:
                pass
    threading.Thread(target=serve, daemon=True).start()
    try:
        yield srv.getsockname()[1]
    finally:
        over.set()
        srv.close()


def _trickle(conn, over):
    while not over.is_set():
        conn.sendall(b"2")
        time.sleep(0.2)


def _talks(conn, over):
    conn.sendall(b"220 hello\r\n")
    f = conn.makefile("rb")
    for line in f:
        if line.upper().startswith(b"QUIT"):
            conn.sendall(b"221 bye\r\n")
            return
        conn.sendall(b"250-hi\r\n250 OK\r\n")


def test_an_email_to_a_server_answering_a_byte_at_a_time_ends_in_its_whole_time(monkeypatch):
    monkeypatch.setattr(mail, "TOTAL_S", LIMIT)
    with _smtp_server(_trickle) as port:
        out, took = timed(mail._within(smtplib.SMTP), "127.0.0.1", port, timeout=mail.TOTAL_S)
    assert not isinstance(out, Hung) and took < LIMIT + SLACK, f"the email took {took:.1f} s"
    assert isinstance(out, OSError), out


def test_an_email_server_that_answers_is_talked_to_as_before():
    with _smtp_server(_talks) as port:
        with mail._within(smtplib.SMTP)("127.0.0.1", port, timeout=mail.TOTAL_S) as server:
            assert server.ehlo()[0] == 250
            assert server.noop()[0] == 250


# ── the voice model's connect ──

class _Session:
    async def send_realtime_input(self, **_):
        raise RuntimeError("1007 None. CONTENT_TYPE_AUDIO is not supported")


class _Live:
    def __init__(self):
        self.opened: list[str] = []

    def connect(self, *, model, config=None):
        @contextlib.asynccontextmanager
        async def _cm():
            self.opened.append(model)
            await asyncio.sleep(0.4)
            yield _Session()
        return _cm()


def test_the_walk_through_the_voice_models_ends_in_its_whole_time(monkeypatch):
    import app.api.voice_ws.live_dial as live_dial
    monkeypatch.setattr(live_dial, "live_model_candidates", lambda: tuple(f"m-{i}" for i in range(8)))
    monkeypatch.setattr(live_dial, "pinned_live_model", lambda: "")
    monkeypatch.setattr(live_dial, "_PROBE_SETTLE_S", 0)
    monkeypatch.setattr(live_dial, "_CONNECT_S", LIMIT)
    live = _Live()
    client = type("_C", (), {"aio": type("_A", (), {"live": live})(),
                             "models": type("_M", (), {"list": staticmethod(lambda: [])})()})()
    began = time.monotonic()
    cm, session, name, err = asyncio.run(live_dial._open_live_session(client, None))
    took = time.monotonic() - began
    assert name == "" and isinstance(err, TimeoutError), err
    assert took < LIMIT + SLACK and len(live.opened) < 8, (took, live.opened)


def test_listing_the_voice_models_is_bounded_by_the_same_time(monkeypatch):
    import app.api.voice_ws.live_dial as live_dial
    monkeypatch.setattr(live_dial, "live_model_candidates", lambda: ())
    monkeypatch.setattr(live_dial, "_CONNECT_S", LIMIT)
    hold = threading.Event()
    client = type("_C", (), {"aio": None, "models": type("_M", (), {
        "list": staticmethod(lambda: hold.wait(10) and [])})()})()

    async def walk():
        # Timed inside the loop: the call's loop lives on, the listing's thread ends on its own.
        began = time.monotonic()
        try:
            return await live_dial._open_live_session(client, None), time.monotonic() - began
        finally:
            hold.set()
    (cm, session, name, err), took = asyncio.run(walk())
    assert took < LIMIT + SLACK, took
    assert name == "" and isinstance(err, TimeoutError), err


@pytest.fixture(autouse=True)
def _no_real_key(monkeypatch):
    monkeypatch.delenv("APNS_USE_SANDBOX", raising=False)

"""Local integration tests of /voice: the real Flask app (`create_app`, mongomock) served
by werkzeug on a real local port, a real WebSocket client (simple_websocket), and only
Gemini faked (`google.genai.Client`). Nothing leaves this machine.

They cover what the unit tests cannot: the socket itself (handshake frames, the 64 KB
message cap, an abrupt hang-up), threads coming back after calls, and the frames a board
and the app actually see.
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import json
import math
import queue
import socket
import struct
import threading
import time
from types import SimpleNamespace as NS

import mongomock
import pytest

pytest.importorskip("google.genai")
simple_websocket = pytest.importorskip("simple_websocket")

from app import db as appdb  # noqa: E402
from app.api.voice_ws import calls  # noqa: E402
from app.api.voice_ws import session as sess  # noqa: E402

SHARED = b"integration-shared-key"
PCM = "audio/pcm;rate=24000"


# ── Fake Gemini ──

def _msg(**kw):
    base = dict(server_content=None, tool_call=None, go_away=None,
                session_resumption_update=None, usage_metadata=None,
                tool_call_cancellation=None)
    base.update(kw)
    return NS(**base)


def _content(**kw):
    sc = dict(model_turn=None, input_transcription=None, output_transcription=None,
              interrupted=False, turn_complete=False)
    sc.update(kw)
    return _msg(server_content=NS(**sc))


def _audio(data):
    return _content(model_turn=NS(parts=[NS(inline_data=NS(data=data, mime_type=PCM),
                                            text=None)]))


class _QuotaError(Exception):
    code = 1011


class _LiveSession:
    """One Live connection: records what it was sent; plays what the test pushes."""

    def __init__(self, gemini):
        self.g = gemini

    async def send_realtime_input(self, **kw):
        if "audio" in kw:
            self.g.audio_in.append(kw["audio"].data)
        else:
            self.g.events.append("start" if "activity_start" in kw else "end")

    async def send_client_content(self, **kw):
        return None

    async def send_tool_response(self, function_responses):
        self.g.tool_answers.extend(function_responses)

    async def receive(self):
        while True:
            try:
                msg = self.g.outbox.get_nowait()
            except queue.Empty:
                await asyncio.sleep(0.01)
                continue
            yield msg
            if msg.server_content is not None and msg.server_content.turn_complete:
                return


class _Gemini:
    """What every `genai.Client` of a test talks to."""

    def __init__(self):
        self.audio_in, self.events, self.tool_answers = [], [], []
        self.outbox: "queue.Queue" = queue.Queue()
        self.connects, self.closed = [], 0
        self.hang = False
        self.refuse = None

    def push(self, *msgs):
        for m in msgs:
            self.outbox.put(m)

    def connect(self, *, model, config=None):
        @contextlib.asynccontextmanager
        async def _cm():
            self.connects.append(model)
            if self.hang:
                await asyncio.sleep(3600)
            if self.refuse:
                raise self.refuse
            try:
                yield _LiveSession(self)
            finally:
                self.closed += 1
        return _cm()


# ── The server ──

@pytest.fixture
def server(monkeypatch):
    from google import genai
    from werkzeug.serving import make_server

    from app.api.server import create_app

    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    db = mongomock.MongoClient().db
    appdb.configure(db)
    gemini = _Gemini()

    class _Client:
        def __init__(self, api_key=None):
            self.aio = NS(live=gemini)
            self.models = NS(list=lambda: [])

    monkeypatch.setattr(genai, "Client", _Client)
    monkeypatch.setattr("app.config.GEMINI_API_KEY", "test-key", raising=False)
    monkeypatch.setattr(sess, "_HMAC_KEY", SHARED)

    async def _nothing(*a, **k):
        return None
    for name, fake in (("_build_cached_instruction", lambda who, channel=None: "x"),
                       ("resolve_speaker_label", lambda who: ""),
                       ("load_recent_turns", lambda who: []),
                       ("speaker_gate", lambda who, channel: False),
                       ("session_context_for", lambda *a: ""),
                       ("remember_live_model", lambda name: None),
                       ("voice_seconds_left", lambda who: 3600.0),
                       ("add_voice_seconds", lambda who, s: None),
                       ("_save_voice_turn", lambda *a: None),
                       ("_learn_voice", _nothing),
                       ("live_model_candidates", lambda: ("fake-live", "fake-2", "fake-3")),
                       ("pinned_live_model", lambda: "fake-live")):
        monkeypatch.setattr(sess, name, fake)
    monkeypatch.setattr(sess, "_resume_cache", sess._ResumeCache(60))

    db["sandy_nodes"].insert_one({"node_id": "8421", "user_id": "u1"})
    db["sandy_nodes"].insert_one({"node_id": "8422", "user_id": "u2"})
    from app.features.device_keys import open_enrolment
    open_enrolment("8421")
    open_enrolment("8422")

    # Every call the server takes is counted, and the test waits for all of them to end
    # before its fakes are undone: a call outliving them would reach the real Gemini.
    active = [0]
    real_stream = sess._voice_stream

    def counted(ws):
        active[0] += 1
        try:
            real_stream(ws)
        finally:
            active[0] -= 1
    monkeypatch.setattr(sess, "_voice_stream", counted)

    srv = make_server("127.0.0.1", 0, create_app(mongo_db=db), threaded=True)
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    clients: list = []
    yield NS(url=f"ws://127.0.0.1:{srv.server_port}/voice", gemini=gemini, db=db,
             clients=clients)
    for ws in clients:
        _close(ws)
    assert _wait(lambda: active[0] == 0, 15), "a call outlived its test"
    srv.shutdown()
    thread.join(5)
    appdb.reset()


_last_ts = [0]


def _hello(device_id, key=SHARED, ts=None):
    if ts is None:
        ts = _last_ts[0] = max(int(time.time() * 1000), _last_ts[0] + 1)
    return {"type": "hello", "device_id": device_id, "ts": ts,
            "hmac": hmac.new(key, f"{device_id}{ts}".encode(), hashlib.sha256).hexdigest()}


def _connect(server, hello):
    ws = simple_websocket.Client.connect(server.url)
    server.clients.append(ws)
    ws.send(hello if isinstance(hello, (str, bytes)) else json.dumps(hello))
    return ws


def _next_json(ws, timeout=5.0):
    """The next text frame (binary audio before it is skipped)."""
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        got = ws.receive(timeout=max(0.05, end - time.monotonic()))
        if isinstance(got, str):
            return json.loads(got)
    raise AssertionError("no text frame in time")


def _wait(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def _tone(ms=40):
    return b"".join(struct.pack("<h", int(4000 * math.sin(2 * math.pi * 180 * n / 16000)))
                    for n in range(16 * ms))


def _call(server, device="8421"):
    """A paired board in its window, through auth_ok and into a call."""
    ws = _connect(server, _hello(device))
    reply = _next_json(ws)
    assert reply["type"] == "auth_ok", reply
    assert _wait(lambda: len(server.gemini.connects) > 0), "Gemini was never dialled"
    return ws


def _close(ws):
    with contextlib.suppress(Exception):
        ws.close()


# ── The handshake ──

def test_a_valid_hello_is_answered_auth_ok(server):
    ws = _connect(server, _hello("8421"))
    reply = _next_json(ws)
    assert reply["type"] == "auth_ok" and reply.get("device_key")
    _close(ws)


# Each hello is made when its test runs: one made at import is stale by then.
@pytest.mark.parametrize("make, code", [
    (lambda: dict(_hello("8421"), hmac="00" * 32), "auth_fail"),
    (lambda: _hello("8421", ts=int(time.time() * 1000) - 120_000), "replay"),
    (lambda: {"type": "hello", "device_id": "8421", "ts": "soon", "hmac": "00"},
     "bad_handshake"),
    (lambda: "not json at all", "bad_handshake"),
])
def test_a_bad_hello_is_refused_with_its_code(server, make, code):
    ws = _connect(server, make())
    assert _next_json(ws) == {"type": "error", "msg": code}
    assert not server.gemini.connects
    _close(ws)


def test_the_same_hello_twice_is_a_replay(server):
    hello = _hello("8421")
    first = _connect(server, hello)
    assert _next_json(first)["type"] == "auth_ok"
    second = _connect(server, hello)
    assert _next_json(second) == {"type": "error", "msg": "replay"}
    _close(first)
    _close(second)


def test_a_message_over_the_cap_closes_the_socket(server):
    ws = simple_websocket.Client.connect(server.url)
    server.clients.append(ws)
    ws.send(b"\x00" * (70 * 1024))
    read = []
    with pytest.raises(simple_websocket.ConnectionClosed):
        for _ in range(50):
            read.append(ws.receive(timeout=0.2))
    assert not [r for r in read if r is not None], "the message was read and answered"
    assert ws.close_reason == 1009
    assert not server.gemini.connects


def test_an_unpaired_board_gets_no_call(server):
    ws = _connect(server, _hello("9999"))
    assert _next_json(ws)["type"] == "auth_ok"
    assert _next_json(ws) == {"type": "error", "msg": "not_paired"}
    assert not server.gemini.connects
    _close(ws)


# ── The call ──

def test_his_voice_reaches_gemini(server):
    ws = _call(server)
    for _ in range(8):
        ws.send(b"\x05\x00" * 640)          # the room
    for _ in range(25):
        ws.send(_tone())                    # a second of him talking
    assert _wait(lambda: len(server.gemini.audio_in) > 10), "his voice never reached Gemini"
    assert "start" in server.gemini.events
    _close(ws)


def test_her_audio_reaches_the_device_in_order(server):
    ws = _call(server)
    chunks = [bytes([i, 0]) * 480 for i in range(1, 6)]
    server.gemini.push(*[_audio(c) for c in chunks], _content(turn_complete=True))
    got = []
    end = time.monotonic() + 5
    while len(got) < len(chunks) and time.monotonic() < end:
        frame = ws.receive(timeout=0.5)
        if isinstance(frame, bytes):
            got.append(frame)
    assert got == chunks
    _close(ws)


def test_barge_in_is_answered_interrupted_and_her_old_reply_never_resumes(server):
    ws = _call(server)
    old, new = b"\x01\x00" * 480, b"\x02\x00" * 480
    server.gemini.push(_audio(old))
    assert ws.receive(timeout=3) == old
    ws.send(json.dumps({"type": "barge_in"}))
    assert _next_json(ws) == {"type": "interrupted"}
    server.gemini.push(_audio(b"\x09\x00" * 480), _content(interrupted=True), _audio(new),
                       _content(turn_complete=True))
    heard = []
    end = time.monotonic() + 3
    while time.monotonic() < end and new not in heard:
        frame = ws.receive(timeout=0.3)
        if isinstance(frame, bytes):
            heard.append(frame)
    assert heard == [new], "stale audio reached the robot after its barge_in"
    _close(ws)


def test_a_hanging_tool_is_answered_as_timed_out_and_the_call_goes_on(server, monkeypatch):
    monkeypatch.setattr(sess, "_dispatch_tool", lambda *a: time.sleep(3) or {"ok": True})
    monkeypatch.setattr(sess, "TOOL_TIMEOUT_S", 0.5)
    ws = _call(server)
    server.gemini.push(_msg(tool_call=NS(function_calls=[NS(id="t1", name="search", args={})])))
    assert _next_json(ws)["type"] == "working"
    assert _wait(lambda: server.gemini.tool_answers, 3)
    assert server.gemini.tool_answers[0].id == "t1"
    assert server.gemini.tool_answers[0].response["output"] == sess._TOOL_TIMED_OUT
    after = b"\x03\x00" * 480
    server.gemini.push(_audio(after), _content(turn_complete=True))
    end = time.monotonic() + 3
    frame = None
    while time.monotonic() < end and frame != after:
        frame = ws.receive(timeout=0.3)
    assert frame == after, "the call did not go on after the tool timed out"
    _close(ws)


def test_a_dial_that_hangs_ends_with_an_error_frame(server, monkeypatch):
    monkeypatch.setattr(sess, "_DIAL_TIMEOUT_S", 0.3)
    server.gemini.hang = True
    ws = _connect(server, _hello("8421"))
    assert _next_json(ws)["type"] == "auth_ok"
    assert _next_json(ws) == {"type": "error", "msg": "live_timeout"}
    _close(ws)


def test_quota_is_its_own_code_and_no_other_model_is_tried(server):
    server.gemini.refuse = _QuotaError("1011 None. You exceeded your current quota")
    ws = _connect(server, _hello("8421"))
    assert _next_json(ws)["type"] == "auth_ok"
    assert _next_json(ws) == {"type": "error", "msg": "live_quota"}
    assert server.gemini.connects == ["fake-live"]
    _close(ws)


def test_an_abrupt_hang_up_closes_gemini_and_frees_the_call(server):
    ws = _call(server)
    assert _wait(lambda: server.db[calls._COLL].count_documents({}) == 1)
    # No close frame: the board's link dropped. shutdown first: on Linux a bare close() while
    # the client's reader thread sits in recv() sends no FIN until that recv returns.
    ws.sock.shutdown(socket.SHUT_RDWR)
    ws.sock.close()
    assert _wait(lambda: server.gemini.closed == 1), "the Gemini session outlived the call"
    assert _wait(lambda: server.db[calls._COLL].count_documents({}) == 0), \
        "the call's claim outlived it"


def test_the_same_board_calling_again_replaces_its_old_call(server, monkeypatch):
    monkeypatch.setattr(calls, "HEARTBEAT_S", 0.1)
    old = _call(server)
    new = _connect(server, _hello("8421"))
    assert _next_json(new)["type"] == "auth_ok"
    assert _next_json(old) == {"type": "error", "msg": "call_replaced"}
    assert _wait(lambda: len(server.gemini.connects) == 2)
    _close(old)
    _close(new)


def test_a_worker_at_its_call_limit_answers_server_busy(server, monkeypatch):
    monkeypatch.setattr(calls, "slots", threading.BoundedSemaphore(1))
    first = _call(server)
    second = _connect(server, _hello("8422"))
    # The slot is taken after the handshake, so the refusal follows its auth_ok.
    assert _next_json(second)["type"] == "auth_ok"
    assert _next_json(second) == {"type": "error", "msg": "server_busy"}
    _close(first)
    _close(second)


def test_calls_coming_and_going_leave_no_threads_behind(server):
    def cycle():
        ws = _call(server)
        ws.send(b"\x00\x00" * 640)
        server.gemini.push(_audio(b"\x01\x00" * 480))      # every pool of the call at work
        assert isinstance(ws.receive(timeout=3), bytes)
        _close(ws)
        assert _wait(lambda: server.gemini.closed == len(server.gemini.connects))

    cycle()                                  # the pools a first call warms
    time.sleep(1)
    before = threading.active_count()
    for _ in range(5):
        cycle()
    assert _wait(lambda: threading.active_count() <= before + 2, 5), \
        f"{threading.active_count() - before} threads left after five calls"

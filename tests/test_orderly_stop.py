"""A deploy or the daily restart: the calls are told and their session kept, and what a chat turn
writes after its reply is written (December audit B4-10, X2-01, B3-07)."""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import textwrap
import threading
import time
import urllib.request
from pathlib import Path

import pytest
from test_voice_call_limits import _silence, _Socket, live  # noqa: F401

from app.utils import stopping

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def stop_soon():
    """The stop signal, a third of a second from now."""
    stopping.STOPPING.clear()
    timer = threading.Timer(0.35, stopping.STOPPING.set)
    timer.start()
    yield
    timer.cancel()
    stopping.STOPPING.clear()


def _frames(ws):
    return [json.loads(d) for d in ws.sent if isinstance(d, str) and '"error"' in d]


@pytest.mark.parametrize("channel, frame", [
    ("الروبوت", {"type": "error", "msg": "restart"}),
    ("مكالمة التطبيق", {"type": "error", "msg": "live_error", "why": "restart"})])
def test_a_call_ends_with_a_word_and_its_session_is_kept(live, stop_soon, monkeypatch, channel, frame):  # noqa: F811
    from app.api.voice_ws import playback, session as sess
    kept = []
    monkeypatch.setattr(sess.resume, "keep", lambda *a: kept.append(a) or True)
    monkeypatch.setattr(sess.resume, "take", lambda *a: ("handle-1", "fake-live"))
    for reader in (playback, sess):
        monkeypatch.setattr(reader, "get_voice_channel", lambda: channel)
    ws = _Socket(_silence())
    took = live(ws, idle_s=30, max_s=60, within_s=8)
    assert took < 3 and _frames(ws) == [frame]
    assert kept and kept[-1][0] == "u1" and kept[-1][2] == "handle-1"


def test_what_she_is_saying_is_let_finish(stop_soon, monkeypatch):
    import asyncio

    from app.api.voice_ws import session as sess
    monkeypatch.setattr(sess, "_RESTART_WAIT_S", 2.0)
    now = time.monotonic()
    state = {"call_deadline": now + 60, "call_started": now, "replying": True}

    async def main():
        watch = asyncio.ensure_future(sess._call_watchdog(state))
        await asyncio.sleep(1.4)
        assert not watch.done()
        state["replying"] = False
        await asyncio.wait_for(watch, 1.0)
    asyncio.run(main())
    assert state["ended"] == "restart"


def test_a_reply_that_never_ends_does_not_hold_the_stop(stop_soon, monkeypatch):
    import asyncio

    from app.api.voice_ws import session as sess
    monkeypatch.setattr(sess, "_RESTART_WAIT_S", 0.5)
    now = time.monotonic()
    state = {"call_deadline": now + 60, "call_started": now, "replying": True}
    asyncio.run(asyncio.wait_for(sess._call_watchdog(state), 4))
    assert state["ended"] == "restart"


def test_the_wait_for_turns_is_bounded(monkeypatch):
    monkeypatch.setattr(stopping, "TURNS_WAIT_S", 0.3)
    stay = threading.Event()
    stopping.in_a_turn(stay.wait, 10)
    began = time.monotonic()
    assert stopping.finish_turns() == 1 and time.monotonic() - began < 2
    stay.set()


def test_the_turn_that_answered_still_writes_when_the_worker_is_stopped(tmp_path):
    """The real gunicorn with this repo's `Procfile` options and hook file, on a small app whose
    turn writes two seconds after its reply, through a pool as the app's turns do."""
    (tmp_path / "small.py").write_text(textwrap.dedent(f"""
        import sys, time
        sys.path.insert(0, {str(ROOT / "cloud")!r})
        from concurrent.futures import ThreadPoolExecutor
        from app.utils.stopping import in_a_turn, watch_signals
        pool = ThreadPoolExecutor(2)

        def turn():
            time.sleep(2)
            pool.submit(open({str(tmp_path / "written")!r}, "w").close).result()

        def app(environ, start_response):
            in_a_turn(turn)
            start_response("200 OK", [("Content-Type", "text/plain")])
            return [b"answered"]
        watch_signals()
    """))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    options = next(ln for ln in (ROOT / "Procfile").read_text().splitlines() if ln.startswith("web:"))
    options = options.split("wsgi:app")[1].split()
    server = subprocess.Popen(
        [sys.executable, "-m", "gunicorn", "--chdir", str(tmp_path), "small:app", *options,
         "--bind", f"127.0.0.1:{port}"], cwd=ROOT, env={**os.environ, "PORT": str(port)},
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        for _ in range(100):
            try:
                assert urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read() == b"answered"
                break
            except OSError:
                time.sleep(0.1)
        else:
            pytest.fail("gunicorn did not start")
        server.send_signal(signal.SIGTERM)
        assert server.wait(timeout=20) == 0
    finally:
        server.kill()
    assert (tmp_path / "written").exists(), server.stdout.read().decode()[-1500:]

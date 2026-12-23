"""The voice path's three ways to fail quietly.

The owner spent a week on one sentence: "it answers once and then ignores me
twice." Every one of these caused it, none of them logged an error, and two of
them printed a line that read like success.

These tests run the real classes from `voice_ws.session` against a fake socket.
No Gemini, no network — the faults were never in either.
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "cloud"))

from app.api.voice_ws.session import _DeviceReader  # noqa: E402


class _SilentSocket:
    """A robot that connected, asked its question, and is now waiting.

    It sends nothing. This is not an error state — it is what every device does
    between the end of a question and the end of the answer.
    """

    def __init__(self):
        self.closed = False
        self.reads = 0

    def receive(self, timeout=None):
        self.reads += 1
        if timeout is None:
            # The old behaviour: park until the device speaks or the socket
            # dies. Nothing here will ever do either — which is the point.
            time.sleep(30)
            return b""
        time.sleep(min(timeout, 0.25))
        return None          # simple_websocket returns None on timeout


class _TalkingSocket:
    def __init__(self, frames):
        self._frames = list(frames)

    def receive(self, timeout=None):
        if self._frames:
            return self._frames.pop(0)
        raise ConnectionError("closed")   # simple_websocket raises on close


def test_a_silent_device_does_not_hold_a_worker_thread():
    """The outage, in one assertion.

    `asyncio.run` waits for the default executor on its way out. A reader parked
    in a no-deadline `receive()` is in that executor, so the whole request hung
    until the robot happened to speak again — measured at six seconds in a
    reproduction, unbounded in production. gunicorn has sixteen threads; each
    hung session took one and never gave it back in time.

    The robot, getting no answer, rebooted itself. That is the restart the owner
    has been chasing.
    """
    sock = _SilentSocket()

    async def main():
        reader = _DeviceReader(sock).start()
        await asyncio.sleep(0.4)          # a session that does its work and ends
        reader.stop()

    started = time.time()
    asyncio.run(main())
    elapsed = time.time() - started

    assert elapsed < 2.0, (
        f"asyncio.run took {elapsed:.1f}s to return after a session that ended "
        "in 0.4s — the reader is parked in the default executor again, and "
        "every session will hold a gunicorn thread hostage")
    assert sock.reads > 1, (
        "the reader never came up for air, so it cannot notice a stop request")


def test_a_quiet_moment_is_not_mistaken_for_a_closed_socket():
    """Silence and hang-up must not look the same.

    With a deadline, `receive()` returns None for "nothing yet" and raises for
    "gone". Reading None as a close ends the session every time the person stops
    to think — she would go deaf mid-conversation for no visible reason.
    """
    sock = _SilentSocket()

    async def main():
        reader = _DeviceReader(sock).start()
        await asyncio.sleep(0.9)          # several quiet polls
        alive = not reader._task.done()   # noqa: SLF001 — that is what we assert
        reader.stop()
        return alive

    assert asyncio.run(main()), (
        "the reader stopped during ordinary silence — a pause in the "
        "conversation now ends the call")


def test_audio_still_arrives_and_in_order():
    """The rewrite must not have cost us the actual job."""
    frames = [bytes([i]) * 4 for i in range(5)]
    sock = _TalkingSocket(frames)

    async def main():
        reader = _DeviceReader(sock).start()
        got = []
        async for chunk in reader.frames():
            got.append(chunk)
        reader.stop()
        return got

    assert asyncio.run(main()) == frames


def test_a_device_that_hung_up_mid_reply_ends_the_bridge_at_once(monkeypatch):
    """The device gone is the only way its side ends (the reader runs till the socket
    closes), so nothing is left to send the rest of her reply to. The bridge used to wait
    twenty seconds on it, writing into a dead socket and holding a gunicorn thread."""
    pytest.importorskip("google.genai")
    from types import SimpleNamespace as NS

    from app.api.voice_ws import session as sess

    class _HangsUp:
        environ: dict = {}

        def __init__(self):
            self.reads = 0

        def receive(self, timeout=None):
            self.reads += 1
            if self.reads > 3:
                raise ConnectionError("closed")
            time.sleep(0.05)
            return b"\x00\x00" * 640

        def send(self, data):
            return None

    class _Talks:
        """Gemini mid-answer: audio keeps coming for a minute."""
        async def send_realtime_input(self, **kw):
            return None

        async def receive(self):
            for _ in range(600):
                await asyncio.sleep(0.1)
                part = NS(inline_data=NS(data=b"\x00\x00" * 2400, mime_type="audio/pcm;rate=24000"),
                          text=None)
                yield NS(server_content=NS(model_turn=NS(parts=[part]), input_transcription=None,
                                           output_transcription=None, interrupted=False,
                                           turn_complete=False),
                         tool_call=None, go_away=None, session_resumption_update=None,
                         usage_metadata=None)

    class _Manager:
        async def __aexit__(self, *a):
            return None

    async def _open(client, config, only=""):
        return _Manager(), _Talks(), "fake-live", None

    monkeypatch.setattr("app.config.GEMINI_API_KEY", "test-key", raising=False)
    for name, fake in (("_build_cached_instruction", lambda who, channel=None: "x"),
                       ("resolve_speaker_label", lambda who: ""),
                       ("load_recent_turns", lambda who: []),
                       ("speaker_gate", lambda who, channel: False),
                       ("session_context_for", lambda *a: ""),
                       ("remember_live_model", lambda name: None),
                       ("voice_seconds_left", lambda who: 3600.0),
                       ("add_voice_seconds", lambda who, s: None),
                       ("_open_live_session", _open)):
        monkeypatch.setattr(sess, name, fake)
    sess.set_voice_identity("u1")
    try:
        started = time.monotonic()
        asyncio.run(asyncio.wait_for(sess._live_session(_HangsUp(), "test"), 10))
        assert time.monotonic() - started < 3, "waited on a reply nobody can hear"
    finally:
        sess.set_voice_identity("")


def test_a_quiet_session_is_kept_alive():
    """Heroku hangs up on a socket that carries almost nothing for 55 seconds.

    It logs H15 and there is no setting to turn it off. A voice session is quiet
    constantly and healthily — the owner is thinking, or she is listening and
    nobody has spoken. Nothing flows, the window expires, and the router closes a
    session that was working.

    What made this expensive to find is that it never looked like one bug. The
    connection died mid-thought, so the reply vanished and any tool call in
    flight died with it. It was reported as "she ignores me sometimes" and as
    "the tools don't work" — two symptoms, one closed socket, and neither of them
    the actual event.
    """
    src = (Path(__file__).resolve().parent.parent
           / "cloud/app/api/voice_ws/session.py").read_text(encoding="utf-8")

    assert "_KEEPALIVE_S" in src, "nothing keeps the voice socket open when quiet"
    assert "_keepalive()" in src, "the keepalive is defined but never started"
    assert "ka.cancel()" in src, (
        "the keepalive task outlives the session — one leaked task per call")

    import re
    m = re.search(r"_KEEPALIVE_S\s*=\s*([\d.]+)", src)
    assert m and float(m.group(1)) <= 45, (
        f"a {m.group(1) if m else '?'}s keepalive leaves no margin under a 55s "
        "router window — one late frame and the session is closed anyway")


def test_outbound_writes_have_their_own_thread():
    """Her voice went choppy because sending queued behind parked readers.

    Audio out and audio in shared the default executor. Every parked reader made
    the next chunk wait, so the stutter got worse the more sessions had hung —
    which is why it seemed to come and go at random.

    A single dedicated worker also gives strict FIFO: audio frames cannot
    overtake each other, and out-of-order audio does not sound like a bug, it
    sounds like a bad line.
    """
    src = (Path(__file__).resolve().parent.parent
           / "cloud/app/api/voice_ws/session.py").read_text(encoding="utf-8")

    assert 'thread_name_prefix="voice-tx"' in src, "no dedicated send thread"
    assert "tx.shutdown(wait=False)" in src, (
        "the send pool is never shut down — one leaked thread per session is "
        "the same slow failure, wearing a different hat")
    assert "run_in_executor(None, ws.send" not in src, (
        "audio is back on the shared executor")


def test_saving_the_turn_does_not_stall_the_audio():
    """A database write sat in the middle of the reply loop, awaited.

    Every end of turn stopped relaying until Mongo answered. Memory is not on
    the critical path: losing it costs a log line, delaying it costs the owner a
    gap at the end of every sentence.
    """
    src = (Path(__file__).resolve().parent.parent
           / "cloud/app/api/voice_ws/session.py").read_text(encoding="utf-8")

    assert "await loop.run_in_executor(None, _save_voice_turn" not in src, (
        "the turn save is awaited inside the reply loop again")
    assert "loop.run_in_executor(None, _save_voice_turn" in src


def test_voice_does_not_stop_to_ask_are_you_sure():
    """Speaking to her must not cost an extra round trip.

    Every gated call made the model ask, wait for an answer and call again —
    so "turn on the flash" took several seconds and ended in a question. The
    owner asked why, and there was no good answer: most of what was gated was
    never destructive. A lamp is un-turned-on by saying the opposite.
    """
    src = (Path(__file__).resolve().parent.parent
           / "cloud/app/api/voice_ws/session.py").read_text(encoding="utf-8")

    assert "تأكيد صوتي" not in src, "the spoken confirmation step is back"
    assert "awaited_confirm" not in src
    assert "DESTRUCTIVE_TOOLS" not in src, (
        "the voice path is gating tools again — holds belong to the brain's "
        "deletes and bulk changes, not to every call")


def test_switching_a_device_on_is_not_treated_as_destruction():
    """Only deletes, cancels and bulk changes wait for a yes; a lamp is undone by
    saying the opposite."""
    from app.brain.ctx import TurnCtx
    from app.brain.tools import execute

    out = execute("device_control", {"device": "nothing", "action": "on"},
                  TurnCtx(user_id=""))
    assert not out.get("needs_confirmation")


def test_tools_do_not_run_on_the_shared_thread_pool():
    """A slow tool must not delay the audio behind it.

    "Turn on the flash" waits on the robot; "what's the weather" waits on the
    internet. Both used the shared executor, so every tool call queued next to
    the socket reads and writes and the slowest one held up her voice.
    """
    src = (Path(__file__).resolve().parent.parent
           / "cloud/app/api/voice_ws/session.py").read_text(encoding="utf-8")

    assert 'thread_name_prefix="voice-tool"' in src
    assert "run_in_executor(\n                    None, _dispatch_tool" not in src
    assert "self.tools.shutdown(wait=False)" in src


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-v"]))

"""Nothing that waits (a robot's answer, the database) holds a call's loop or his turn, and her
words for the robot are said in time or on the phone (December audit B4-11, B4-14, B4-15, B4-21,
B7a-15)."""
from __future__ import annotations

import asyncio
import threading
import time

import pytest
from brain_fakes import A, brain_db  # noqa: F401


from test_voice_relay import _audio, _content, _Gemini, _Ws, alone  # noqa: E402

from app.api.voice_ws import _config, memory, playback  # noqa: E402
from app.features import radio_store as R  # noqa: E402
from app.features import robot_voice as V  # noqa: E402
from app.features import speaker_id  # noqa: E402
from app.utils import thread_pool  # noqa: E402
from app.utils.user_profiles import active_user_profile_context  # noqa: E402

A_SECOND = b"\x01\x00" * 24000


@pytest.fixture
def deaf(monkeypatch):
    """A robot that is linked and never answers: each command waits a second."""
    V._reset_for_tests()
    asked = []

    def open_on_robot(node_id):
        asked.append(threading.current_thread().name)
        time.sleep(1.0)
        return False
    monkeypatch.setattr(R, "open_on_robot", open_on_robot)
    monkeypatch.setattr(V, "route", lambda uid: ("n1", ""))
    yield asked
    V._reset_for_tests()


def _on_the_app(coro):
    channel = memory._channel_name.set(_config._APP_CHANNEL)
    try:
        return asyncio.run(coro)
    finally:
        memory._channel_name.reset(channel)


def test_a_robot_that_does_not_answer_never_stops_the_calls_loop(deaf):
    worst = [0.0]

    async def lag():
        while True:
            t0 = time.monotonic()
            await asyncio.sleep(0.02)
            worst[0] = max(worst[0], time.monotonic() - t0)

    async def main():
        watch = asyncio.ensure_future(lag())
        await alone(_Ws(), _Gemini([_audio(A_SECOND), lambda g: asyncio.sleep(0.3)]), {})
        watch.cancel()
    _on_the_app(main())
    assert deaf and worst[0] < 0.5


def test_a_robot_that_never_opens_its_socket_leaves_her_voice_to_the_phone(deaf, monkeypatch):
    monkeypatch.setattr(playback, "_ROBOT_OPEN_S", 0.2)
    ws, state = _Ws(), {}
    first, second = A_SECOND, b"\x02\x00" * 24000
    _on_the_app(alone(ws, _Gemini([_audio(first), lambda g: asyncio.sleep(0.8), _audio(second),
                                   _content(turn_complete=True)]), state))
    assert b"".join(ws.audio()) == first + second           # whole, in order, on the phone
    off = [f for f in ws.frames() if f["type"] == "robot_voice"]
    assert off == [{"type": "robot_voice", "on": True},
                   {"type": "robot_voice", "on": False, "why": "offline"}]
    assert state["robot_node"] is None and not V.speaking("n1")   # his microphone is heard again


def test_old_words_are_not_said_when_a_socket_opens_later(deaf, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(V.time, "monotonic", lambda: clock[0])
    V.push("n1", A_SECOND)
    clock[0] += V.OPEN_WAIT_S + 1
    assert not V.pending("n1")
    V.push("n1", A_SECOND)
    clock[0] += V.OPEN_WAIT_S + 1
    with V.attached("n1"):              # it opened for a station
        assert V.take("n1") is None


def test_words_a_long_reply_still_has_are_not_old(deaf, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(V.time, "monotonic", lambda: clock[0])
    V.push("n1", A_SECOND)
    with V.attached("n1"):
        clock[0] += V.OPEN_WAIT_S + 5     # still being said
        assert V.pending("n1") and V.take("n1") is not None
    # Its socket closed under them: asked again, they are said.
    clock[0] += V.OPEN_DELAY_S
    assert V.pending("n1")


def test_a_face_that_does_not_answer_never_holds_the_radio(brain_db, monkeypatch):  # noqa: F811
    from app.features import idle_life, robot_busy
    shown, release = threading.Event(), threading.Event()

    def slow(*a, **k):
        release.wait(5)            # a face that answers only once the test lets it
        shown.set()
        return 0
    monkeypatch.setattr(robot_busy, "show_on_robots", slow)
    monkeypatch.setattr(idle_life, "radio_changed", slow)
    with active_user_profile_context(A):
        R.start({"uuid": "s", "name": "s", "url": "https://ok/s", "backups": []}, R.ROBOT, node_id="n1")
    assert not shown.is_set(), "the radio waited for the face"
    release.set()
    assert shown.wait(3)


def test_the_last_state_is_the_one_shown():
    """Asked again while it runs, it runs once more after; asked many times, not many times."""
    runs, state, go = [], ["old"], threading.Event()

    def show():
        seen = state[0]
        go.wait(3)
        runs.append(seen)
    thread_pool.submit_latest("k", show, "t")
    time.sleep(0.1)
    state[0] = "new"
    for _ in range(5):
        thread_pool.submit_latest("k", show, "t")
    go.set()
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline and "k" in thread_pool._latest:
        time.sleep(0.01)
    assert runs == ["old", "new"]


def test_a_robot_turn_reads_his_print_once(brain_db, monkeypatch):  # noqa: F811
    from app.api.voice_ws import speaker
    reads = []
    real = type(brain_db["x"]).find_one

    def counted(self, *a, **k):
        if self.name in (speaker_id._COLLECTION, speaker_id._ENROLL_COLL):
            reads.append(self.name)
        return real(self, *a, **k)
    monkeypatch.setattr(type(brain_db["x"]), "find_one", counted)
    monkeypatch.setattr(speaker_id, "can_save", lambda: True)
    monkeypatch.setattr(speaker_id, "get_db", lambda: brain_db)
    monkeypatch.setattr(speaker, "_stm_chat_id", lambda: "u1")

    def turn():
        speaker_id.add_enrollment_clip("u1", b"\0" * speaker_id._ENROLL_MIN_BYTES)
        speaker._verify_owner(b"\0\0", "u1")
    turn()
    assert len(reads) == 2
    turn()
    assert len(reads) == 2
    # He starts teaching her: from the very next turn it counts.
    assert speaker_id.start_enrollment("u1")
    turn()
    assert speaker_id.enrollment_progress("u1") == 1

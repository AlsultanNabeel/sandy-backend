"""Whose voice a turn is, is judged on that turn alone (B4-01): the owner's words a moment before
may not unlock his account for the next one who talks. And a robot nobody paired takes one call's
place, never every one (B4-07)."""
from __future__ import annotations

import asyncio
import threading
from types import SimpleNamespace as NS

import numpy as np
import pytest
from test_listen_session import QUIET, _Reader, _Session

from app.api.voice_ws import calls, carried, session as sess, speaker, turn_detector


def _voice(hz, amp=9000):
    t = np.arange(len(QUIET) // 2) / 16000
    wave = sum(np.sin(2 * np.pi * hz * k * t) / k for k in (1, 2, 3))
    return (wave * amp / 2).astype("<i2").tobytes()


OWNER, STRANGER = _voice(125), _voice(250)


def test_the_second_speaker_is_judged_on_his_own_words(monkeypatch):
    judged = []

    async def verify(session, pcm):
        judged.append(pcm)
    monkeypatch.setattr(turn_detector, "_verify_and_inject", verify)
    recent = speaker._RecentAudio()
    talk = [QUIET] * 6 + [OWNER] * 40 + [QUIET] * 40 + [STRANGER] * 25 + [QUIET] * 40
    asyncio.run(turn_detector._device_to_live(_Reader(talk), _Session(), recent, verify=True, live_state={}))
    assert len(judged) == 2, len(judged)
    assert OWNER in judged[0] and STRANGER not in judged[0]
    assert STRANGER in judged[1] and OWNER not in judged[1]
    assert OWNER not in recent.snapshot()                 # what a tool's check reads
    # His whole sentence, its first moment too (what was held until it was surely speech).
    assert judged[1].count(STRANGER) == 25


def test_a_word_too_short_to_tell_is_not_called_a_stranger_nor_the_owner(monkeypatch):
    from app.features import speaker_id
    monkeypatch.setattr(speaker, "_stm_chat_id", lambda: "u1")
    for name, answer in (("has_profile", True), ("profile_state", "ok"), ("get_profile_vector", [1.0]),
                         ("can_verify", True), ("another_voice", False),
                         ("verify_speaker", (True, 0.9))):
        monkeypatch.setattr(speaker_id, name, lambda *a, answer=answer, **k: answer)
    assert speaker._verify_owner(b"\0\0" * 4000, "u1") is None
    assert speaker._verify_owner(b"\0\0" * 16000, "u1") is True


class _Socket(NS):
    def send(self, data):
        self.sent.append(data)


@pytest.mark.parametrize("who, runs", [("", 1), ("u1", 3)])
def test_robots_nobody_paired_hold_one_call_between_them(monkeypatch, who, runs):
    monkeypatch.setattr(calls, "slots", threading.BoundedSemaphore(6))
    monkeypatch.setattr(sess, "_authenticate", lambda ws, remote: True)
    for reader in (carried, sess):
        monkeypatch.setattr(reader, "get_voice_identity", lambda: who)
    go, ran = threading.Event(), []

    async def live(ws, remote):
        ran.append(1)
        go.wait(3)
    monkeypatch.setattr(sess, "_live_session", live)
    sockets = [_Socket(sent=[]) for _ in range(3)]
    threads = [threading.Thread(target=sess._voice_stream, args=(ws,)) for ws in sockets]
    for t in threads:
        t.start()
    for t in threads:
        t.join(0.3)
    go.set()
    for t in threads:
        t.join(3)
    assert len(ran) == runs and sum("server_busy" in str(ws.sent) for ws in sockets) == 3 - runs

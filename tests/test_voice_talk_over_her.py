"""Talking over her on the app's call stops her at once (B4-02), not when the audio already
made has all been read, and in the last seconds of a reply that is finished but still playing."""
from __future__ import annotations

import asyncio
import json
import time

from test_voice_app_mic import _app_frame
from test_voice_relay import _audio, _content, _Gemini, _Reader, _relay, _Ws, alone

from app.api.voice_ws import session as sess, turn_detector
from app.api.voice_ws.speaker import _RecentAudio

SECOND = b"\x01\x00" * 24000
NEW = b"\x02\x00" * 2400
CUT = json.dumps({"type": "interrupted"})


def test_a_long_reply_stops_within_a_moment_of_his_voice(monkeypatch):
    monkeypatch.setattr(sess, "_OUT_AHEAD_MAX_S", 0.2)
    reader, ws, state = _Reader(), _Ws(), {}
    gemini = _Gemini([_audio(SECOND) for _ in range(40)]
                     + [_content(interrupted=True), _audio(NEW), _content(turn_complete=True)])

    async def main():
        call = asyncio.ensure_future(alone(ws, gemini, state, reader))
        await asyncio.sleep(0.4)
        before = len(ws.audio())
        reader.on_talk_over()
        began = time.monotonic()
        await asyncio.wait_for(call, 5)
        return before, time.monotonic() - began
    before, took = asyncio.run(main())
    assert took < 2, f"she talked over him for {took:.1f}s"
    assert ws.audio()[before:] == [NEW], "the old reply went on, or the new one was lost"
    assert ws.sent.count(CUT) == 1


def test_the_tail_of_a_finished_reply_is_dropped_and_the_next_one_plays():
    reader = _Reader()
    ws, _ = _relay(_Gemini([_audio(SECOND * 3), _content(turn_complete=True),
                            lambda g: reader.on_talk_over(), lambda g: reader.on_talk_over(),
                            lambda g: asyncio.sleep(0.05),
                            _audio(NEW), _content(turn_complete=True)]), reader=reader)
    assert ws.audio() == [SECOND * 3, NEW] and ws.sent.count(CUT) == 1
    assert ws.sent.index(CUT) < ws.sent.index(NEW)


def test_with_nothing_playing_nothing_is_said():
    reader = _Reader()
    ws, _ = _relay(_Gemini([lambda g: reader.on_talk_over(), lambda g: asyncio.sleep(0.05),
                            _audio(NEW), _content(turn_complete=True)]), reader=reader)
    assert ws.audio() == [NEW] and CUT not in ws.sent


class _Mic:
    dropped = 0
    barged_at = None

    def __init__(self, chunks):
        self.chunks, self.cuts = chunks, 0

    def on_talk_over(self):
        self.cuts += 1

    def pending(self):
        return 0

    async def frames(self):
        for c in self.chunks:
            yield c


class _Session:
    async def send_realtime_input(self, **kw):
        return None


def _hears(voiced, state):
    quiet = b"\x05\x00" * 640
    mic = _Mic([quiet] * 10 + [_app_frame(2000)] * voiced + [quiet] * 40)
    asyncio.run(turn_detector._device_to_live(mic, _Session(), _RecentAudio(), verify=False, live_state=state))
    return mic.cuts


def test_the_detector_says_it_when_he_talks_and_not_for_a_cough():
    def answering():
        return {"replying": True, "last_out_at": time.monotonic()}
    assert _hears(60, answering()) and not _hears(4, answering())
    assert _hears(60, {}) and not _hears(8, {})        # her tail: a word opens a turn, talk cuts her

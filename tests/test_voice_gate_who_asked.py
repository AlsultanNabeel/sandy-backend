"""Whose voice a sensitive request is judged on: the one who asked, on his own last sentence.
Never the one who talks while it runs, never the one before him, never the quiet after a word
too short to tell.

The real call runs here (`_live_session`: our detector, the gate, `_verify_owner`,
`verify_speaker`) with a fake socket and a fake Gemini. Only the model that turns a voice into
a print is replaced: here a print is how much of each speaker's own pitch a sound holds, so a
mix of two people looks like a mix."""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace as NS

import numpy as np
import pytest
from brain_fakes import brain_db  # noqa: F401
from test_listen_session import QUIET, _content, _Gemini, _Reader, _Room, _Session, _speech, call  # noqa: F401

from call_source import fake_in_call

from app.api.voice_ws import speaker, turn_detector
from app.features import speaker_id

HZ = {"owner": 125, "guest": 200}


def _voice(hz, amp=9000):
    # A whole second cut in frames, so the pitch runs on from one frame to the next.
    t = np.arange(16000) / 16000
    wave = sum(np.sin(2 * np.pi * hz * k * t) / k for k in (1, 2, 3))
    pcm = (wave * amp / 2).astype("<i2").tobytes()
    return [pcm[i:i + len(QUIET)] for i in range(0, len(pcm), len(QUIET))]


VOICES = {who: _voice(hz) for who, hz in HZ.items()}


def _print_of(x):
    if len(x) < speaker_id._MIN_SAMPLES:
        return None
    t = np.arange(len(x)) / 16000
    return speaker_id._normalize(np.array(
        [abs(np.sum(x * np.exp(-2j * np.pi * hz * t))) for hz in HZ.values()], dtype="float32"))


@pytest.fixture()
def owner_known(monkeypatch):
    monkeypatch.setattr(speaker, "_stm_chat_id", lambda: "u1")
    monkeypatch.setattr(speaker_id, "_embed_samples", _print_of)
    for name, answer in (("is_available", True), ("has_profile", True), ("profile_state", "ok"),
                         ("can_verify", True), ("get_profile_vector", np.array([1, 0], "float32"))):
        monkeypatch.setattr(speaker_id, name, lambda *a, answer=answer: answer)


class _TwoPeople(_Room):
    """The room, with a named voice at each time."""

    def receive(self, timeout=None):
        time.sleep(0.04)
        now = time.monotonic() - self.t0
        if now >= self.hangup:
            raise ConnectionError("hung up")
        for start, end, who in self.script:
            if start <= now < end:
                return VOICES[who][int(now * 25) % 25]
        return QUIET


class _AsksAt(_Gemini):
    """Calls a gated tool at `at` seconds, for the turn that closed last before then."""

    def __init__(self, at):
        super().__init__()
        self.at, self.t0, self.asked = at, time.monotonic(), False

    async def receive(self):
        if self.asked:
            await asyncio.sleep(30)
        self.asked = True
        self._told = self._told or asyncio.Event()
        await asyncio.sleep(max(0.0, self.at - (time.monotonic() - self.t0)))
        yield NS(server_content=None, go_away=None, session_resumption_update=None,
                 tool_call=NS(function_calls=[NS(id="1", name="undo", args={})]))
        await self._answered.wait()
        for r in _speech("طيب"):
            yield r


def _answer(call, monkeypatch, script, at, hangup):  # noqa: F811
    fake_in_call(monkeypatch, "speaker_gate", lambda who, channel: True)
    ran = []
    fake_in_call(monkeypatch, "_dispatch_tool",
                       lambda name, *a: ran.append(name) or {"ok": True, "reply": "رجّعت"})
    gemini = _AsksAt(at)
    call.run(_TwoPeople(script, hangup), gemini)
    refused = "مين معي" in gemini.tool_answers[0].response["output"]
    assert ran == ([] if refused else ["undo"])
    return refused, [t for _, t in gemini.texts if "المتحدث الحالي" in t]


def test_the_owner_talking_over_it_does_not_let_a_guests_request_through(call, monkeypatch, owner_known):  # noqa: F811
    refused, notes = _answer(call, monkeypatch, [(0.5, 2.0, "guest"), (3.3, 6.0, "owner")], 4.8, 6.3)
    assert "شخص آخر" in notes[0]
    assert refused, "the guest's request ran on the owner's voice"


def test_a_guest_talking_over_it_does_not_stop_the_owners_request(call, monkeypatch, owner_known):  # noqa: F811
    refused, notes = _answer(call, monkeypatch, [(0.5, 2.0, "owner"), (3.3, 6.0, "guest")], 4.8, 6.3)
    assert "تطابقت" in notes[0] and "ما تطابقت" not in notes[0]
    assert not refused, "the owner's request was judged on the guest's voice"


@pytest.mark.parametrize("first, then, refuses", [("owner", "guest", True), ("guest", "owner", False)])
def test_the_one_who_asked_last_is_the_one_judged(call, monkeypatch, owner_known, first, then, refuses):  # noqa: F811
    refused, notes = _answer(call, monkeypatch, [(0.5, 2.0, first), (3.3, 4.8, then)], 6.3, 8.5)
    assert len(notes) == 2
    assert ("شخص آخر" in notes[0], "شخص آخر" in notes[1]) == (first == "guest", then == "guest")
    assert refused is refuses


def test_each_of_many_turns_is_its_own_speakers(monkeypatch, owner_known):
    order = ["owner", "guest", "owner", "guest", "guest", "owner"]
    talk = [QUIET] * 6
    for who in order:
        talk += VOICES[who] + VOICES[who][:10] + [QUIET] * 30
    verdicts = []
    real = speaker._verify_owner

    async def verify(session, pcm):
        verdicts.append(real(pcm, "u1"))
    monkeypatch.setattr(turn_detector, "_verify_and_inject", verify)
    asyncio.run(turn_detector._device_to_live(_Reader(talk), _Session(), speaker._RecentAudio(),
                                     verify=True, live_state={}))
    assert verdicts == [who == "owner" for who in order]


def test_the_quiet_after_a_short_yes_is_not_his_voice(monkeypatch, owner_known):
    """«آه» is a third of a second; with the quiet that closes the turn it passed for a sentence
    and was judged on almost nothing."""
    judged = []

    async def verify(session, pcm):
        judged.append(pcm)
    monkeypatch.setattr(turn_detector, "_verify_and_inject", verify)
    recent = speaker._RecentAudio()
    talk = [QUIET] * 6 + VOICES["owner"][:9] + [QUIET] * 30
    asyncio.run(turn_detector._device_to_live(_Reader(talk), _Session(), recent, verify=True, live_state={}))
    assert len(judged[0]) == 9 * len(QUIET) and QUIET not in judged[0]
    assert recent.turn == judged[0]
    assert speaker._verify_owner(recent.turn, "u1") is None      # neither him nor a stranger


def test_what_was_said_while_she_listened_is_the_last_voice_too(owner_known):
    """The owner asked her to listen; a guest's words after that are what a request is judged on."""
    from app.api.voice_ws import listen

    lis = listen.Listening("u1", "s1", "ar", now=time.monotonic())
    lis.begin(time.monotonic())
    recent = speaker._RecentAudio()
    recent.turn = b"".join(VOICES["owner"])
    talk = [QUIET] * 6 + VOICES["guest"] + [QUIET] * 30
    asyncio.run(turn_detector._device_to_live(_Reader(talk), _Session(), recent, verify=True,
                                     live_state={"listen": lis}))
    assert speaker._verify_owner(recent.turn, "u1") is False


# ── Two people inside one turn: no pause long enough to end it ──

@pytest.mark.parametrize("parts, request_, note", [
    ([("owner", 3.0)], True, True),
    ([("owner", 1.6), (None, 0.8), ("owner", 1.6)], True, True),        # his own pause is not a stranger
    ([("owner", 3.0), ("guest", 1.2)], None, None),                     # the guest's words on the owner's voice
    ([("guest", 1.2), ("owner", 3.0)], None, True),                     # he is talking now; the request may be the guest's
    ([("guest", 2.0), ("owner", 7.0)], None, True),                     # older than the five seconds of the print
    ([("guest", 3.0)], False, False),
])
def test_a_mix_of_two_people_is_nobodys_yes(owner_known, parts, request_, note):
    pcm = b"".join(b"".join((VOICES.get(who, [QUIET] * 25) * 8)[:round(s * 25)]) for who, s in parts)
    assert speaker._verify_owner(pcm, "u1") is request_
    assert speaker._verify_owner(pcm, "u1", False) is note


def test_a_guest_who_goes_on_from_the_owners_words_runs_nothing(call, monkeypatch, owner_known):  # noqa: F811
    fake_in_call(monkeypatch, "speaker_gate", lambda who, channel: True)
    ran = []
    fake_in_call(monkeypatch, "_dispatch_tool",
                       lambda name, *a: ran.append(name) or {"ok": True, "reply": "رجّعت"})
    gemini = _AsksAt(6.3)
    call.run(_TwoPeople([(0.5, 3.3, "owner"), (3.3, 4.6, "guest")], 7.5), gemini)
    (note,) = [t for _, t in gemini.texts if "المتحدث الحالي" in t]
    assert "ما قدرتي تتأكدي" in note and not ran
    assert "أكتر من صوت" in gemini.tool_answers[0].response["output"]

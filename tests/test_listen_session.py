"""Listening mode inside a call (phase eight): after «اسمعي وانتي ساكتة» and her one word,
nothing he or anyone says reaches Gemini Live, the call's own limits do not end it, and it
ends on «خلصت», the robot's wake word, the app's button, two hours or ten quiet minutes.

These run the real `_live_session` with a fake socket (a scripted room), a fake Gemini that
calls `listen_start`, and a scripted transcriber; the clocks are shrunk.
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from types import SimpleNamespace as NS

import numpy as np
import pytest
from brain_fakes import brain_db  # noqa: F401

from call_source import fake_in_call


_FRAME_S = 0.04


def _tone(level: float) -> bytes:
    t = np.arange(int(16000 * _FRAME_S)) / 16000
    return (level * np.sqrt(2) * np.sin(2 * np.pi * 160 * t)).astype("<i2").tobytes()


QUIET, VOICE = _tone(5), _tone(3000)


class _Room:
    """The device: a timeline of (seconds, what) — "voice", "quiet", a text frame, or
    "hangup" — then quiet until `hangup`."""

    environ: dict = {}

    def __init__(self, script, hangup: float):
        self.script, self.hangup = script, hangup
        self.t0 = time.monotonic()
        self.sent = []
        self._texts_sent: set = set()
        self.lock = threading.Lock()

    def receive(self, timeout=None):
        time.sleep(_FRAME_S)
        now = time.monotonic() - self.t0
        if now >= self.hangup:
            raise ConnectionError("hung up")
        for i, (start, end, what) in enumerate(self.script):
            # A text frame the device sent waits until it is read, as on a real socket: a
            # server slow to read in its window (a busy suite) used to lose it.
            if what != "voice" and start <= now and i not in self._texts_sent:
                self._texts_sent.add(i)
                return what
            if what == "voice" and start <= now < end:
                return VOICE
        return QUIET

    def send(self, data):
        with self.lock:
            self.sent.append((time.monotonic(), data))

    def frames(self):
        return [(t, json.loads(d)) for t, d in self.sent if isinstance(d, str) and d.startswith("{")]

    def at(self, **match):
        return [t for t, f in self.frames() if all(f.get(k) == v for k, v in match.items())]


def _content(**kw):
    base = dict(input_transcription=None, output_transcription=None, interrupted=None,
                model_turn=None, turn_complete=None)
    base.update(kw)
    return NS(server_content=NS(**base), tool_call=None, go_away=None,
              session_resumption_update=None)


def _speech(text):
    audio = NS(inline_data=NS(data=b"\x00\x00" * 4800, mime_type="audio/pcm;rate=24000"), text=None)
    return [_content(model_turn=NS(parts=[audio]), output_transcription=NS(text=text)),
            _content(turn_complete=True)]


class _Gemini:
    """Hears him ask (`words`), calls `listen_start` (with `args`), says her word, and answers
    each text it is sent (`again`: by calling `listen_start` once more on its own)."""

    def __init__(self, args=None, words="اسمعي وانتي ساكتة", again=False):
        self.args = args or {}
        self.words = words
        self.again = again
        self.sends = []          # (time, kind)
        self.texts = []          # (time, text)
        self.tool_answers = []
        self._answered = asyncio.Event()
        self._told = None
        self._first = True

    async def send_realtime_input(self, **kw):
        self.sends.append((time.monotonic(), next(iter(kw))))

    async def send_client_content(self, turns, turn_complete=True):
        self.texts.append((time.monotonic(), turns[0].parts[0].text))
        self._told.set()

    async def send_tool_response(self, function_responses):
        self.tool_answers.extend(function_responses)
        self._answered.set()

    async def receive(self):
        if self._told is None:
            self._told = asyncio.Event()
        if self._first:
            self._first = False
            if self.words:
                yield _content(input_transcription=NS(text=self.words))
            yield NS(server_content=None, go_away=None, session_resumption_update=None,
                     tool_call=NS(function_calls=[NS(id="1", name="listen_start", args=self.args)]))
            await self._answered.wait()
            for r in _speech("ماشي، بسمعك"):
                yield r
            return
        await self._told.wait()
        self._told.clear()
        if self.again:
            # The live model's own call after «done», with no word of his: the loop of 10 Dec.
            self._answered.clear()
            yield NS(server_content=None, go_away=None, session_resumption_update=None,
                     tool_call=NS(function_calls=[NS(id=f"again{len(self.texts)}",
                                                     name="listen_start", args={})]))
            await self._answered.wait()
            for r in _speech("ماشي، بسمعك"):
                yield r
            return
        for r in _speech("بدك ملخص؟"):
            yield r


class _Manager:
    async def __aexit__(self, *a):
        return None


@pytest.fixture()
def call(monkeypatch, brain_db):  # noqa: F811
    from app.api.voice_ws import _config, handshake, listen, live_relay, memory, session as sess
    from app.brain import tools_listen

    monkeypatch.setenv("SANDY_FLAGS", '{"listen": ["u1"]}')
    monkeypatch.setattr("app.config.GEMINI_API_KEY", "test-key", raising=False)
    monkeypatch.setattr(sess, "_build_cached_instruction", lambda who, channel=None: "تعليمات")
    monkeypatch.setattr(sess, "resolve_speaker_label", lambda who: "سامي")
    monkeypatch.setattr(sess, "load_recent_turns", lambda who: [])
    monkeypatch.setattr(sess, "speaker_gate", lambda who, channel: False)
    monkeypatch.setattr(sess, "session_context_for", lambda *a: "")
    monkeypatch.setattr(sess, "remember_live_model", lambda name: None)
    monkeypatch.setattr(sess, "voice_seconds_left", lambda who: 3600.0)
    monkeypatch.setattr(live_relay, "_save_voice_turn", lambda *a: None)
    seconds = {"voice": [], "listen": []}
    monkeypatch.setattr(sess, "add_voice_seconds", lambda who, s: seconds["voice"].append(s))
    monkeypatch.setattr(sess, "add_listen_seconds", lambda who, s: seconds["listen"].append(s))
    monkeypatch.setattr(sess, "_CALL_IDLE_S", 60.0)
    monkeypatch.setattr(listen, "FLUSH_GAP_S", 0.3)
    monkeypatch.setattr(listen, "CUE_S", 0.1)

    heard = []
    monkeypatch.setattr("app.integrations.gemini_stt.transcribe",
                        lambda parts, hint="": ([heard.pop(0) if heard else "كلام" for _ in parts], {}))
    monkeypatch.setattr(tools_listen, "_summarised", lambda said, uid: {
        "title": "اجتماع", "summary": "حكوا عن المشروع.", "points": ["التسليم الخميس"],
        "tasks": [{"text": "سلّم المشروع", "due": "الخميس"}]})
    states = []
    real_watchdog = sess._call_watchdog

    async def _watchdog(state):
        states.append(state)
        return await real_watchdog(state)
    monkeypatch.setattr(sess, "_call_watchdog", _watchdog)

    memory.set_voice_identity("u1")
    memory.set_voice_channel(_config._ROBOT_CHANNEL)
    handshake._caps_var.set(("listen",))

    def run(room, gemini, limit=20.0):
        async def _open(client, config, only=""):
            gemini.config = config
            return _Manager(), gemini, "fake-live", None
        monkeypatch.setattr(sess, "_open_live_session", _open)
        asyncio.run(asyncio.wait_for(sess._live_session(room, "test"), limit))
        # The background save: whatever the shared pool holds has run.
        from app.utils.thread_pool import sandy_executor
        sandy_executor.submit(lambda: None).result(timeout=5)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and any(
                r["status"] in ("open", "ended") for r in brain_db["sandy_listen"].find()):
            time.sleep(0.05)
        return states[-1]

    yield NS(sess=sess, run=run, heard=heard, seconds=seconds, listen=listen, db=brain_db)
    memory.set_voice_identity("")
    memory.set_voice_channel("")
    handshake._caps_var.set(())


def _between(gemini, start, end):
    return [k for t, k in gemini.sends if start <= t <= end] + \
           [x for t, x in gemini.texts if start <= t <= end]


def _rows(db):
    return list(db["sandy_listen"].find())


def _notes(db):
    return list(db["sandy_entries"].find({"kind": "note"}))


def test_nothing_reaches_live_while_listening_and_khalast_ends_it(call):
    call.heard[:] = ["ساندي شو رأيك بهالشي؟", "خلصت"]
    room = _Room([(1.0, 2.0, "voice"), (4.0, 4.6, "voice")], hangup=9.0)
    gemini = _Gemini()
    state = call.run(room, gemini)

    (on,), (off,) = room.at(type="mode", mode="listen"), room.at(type="mode", mode="talk")
    assert on < off
    # A question to her, and his whole time listening: not one byte, turn or text for Live.
    assert _between(gemini, on, off) == []
    # Out of it: one text asking him what to keep, and only then.
    assert [x for t, x in gemini.texts if t >= off][0].startswith("[خلص وضع الاستماع")
    assert len(gemini.texts) == 1
    # The first time, the consent sentence is in her word's instructions.
    assert "لازم يعرفوا" in gemini.tool_answers[0].response["output"]
    rows = _rows(call.db)
    assert len(rows) == 1 and rows[0]["status"] == "saved"   # the call ended: kept by itself
    from app.features import listen_store
    assert listen_store.lines(rows[0]) == ["ساندي شو رأيك بهالشي؟", "خلصت"]
    assert state["listened_s"] > 2


def test_after_the_button_her_own_listen_start_opens_no_new_session(call):
    """10 Dec 2026: he tapped «done», she was told to ask what to keep, called `listen_start`
    herself and went silent again; every tap said nothing was heard and started over."""
    call.heard[:] = ["حكي"]
    room = _Room([(1.0, 1.5, "voice"), (3.0, 3.2, '{"type":"listen_end","by":"button"}')],
                 hangup=7.0)
    gemini = _Gemini(again=True)
    call.run(room, gemini)
    assert len(room.at(type="mode", mode="listen")) == 1, room.frames()
    assert len(room.at(type="mode", mode="talk")) == 1
    refused = gemini.tool_answers[-1].response["output"]
    assert refused.startswith("[ما بلّش الاستماع")
    assert len(_rows(call.db)) == 1


@pytest.mark.parametrize("words", [
    "تابعيلي أسعار الذهب كل ساعة وخبريني إذا نزل", "keep an eye on gold prices every hour", ""])
def test_a_request_that_is_not_to_listen_never_opens_it(call, words):
    room = _Room([], hangup=3.0)
    gemini = _Gemini(words=words)
    call.run(room, gemini)
    assert not room.at(type="mode", mode="listen")
    assert not _rows(call.db)
    out = gemini.tool_answers[0].response["output"]
    assert "Listening did not start" in out or "ما بلّش الاستماع" in out


@pytest.mark.parametrize("words", ["اسمعي وانتي ساكتة", "بدي أحكي مع صاحبي، اسمعي بلا ما تردي",
                                   "just listen", "Sandy, listen without replying",
                                   "take notes of this meeting"])
def test_his_words_asking_for_it_open_it(words):
    from app.api.voice_ws.listen import asks_to_listen
    assert asks_to_listen(words)
    assert not asks_to_listen("ذكريني بكرا الساعة ٥")
    assert asks_to_listen("اه كمّلي", go_on=True) and not asks_to_listen("اه كمّلي")


def test_the_calls_own_limits_wait_while_listening_and_move_on_after(call, monkeypatch):
    fake_in_call(monkeypatch, "_CALL_IDLE_S", 1.0)
    fake_in_call(monkeypatch, "_CALL_MAX_S", 3.0)
    call.heard[:] = ["حكي", "خلصنا"]
    room = _Room([(1.0, 1.5, "voice"), (4.5, 5.0, "voice")], hangup=7.0)
    gemini = _Gemini()
    state = call.run(room, gemini)
    errors = [f for _, f in room.frames() if f.get("type") == "error"]
    (off,) = room.at(type="mode", mode="talk")
    # Over three seconds listening with a one-second idle and a three-second call: not ended.
    early = [t for t, f in room.frames() if f.get("type") == "error" and t < off]
    assert not early, errors
    # The deadline moved on by the time listened; the last understood turn is the exit.
    assert state["call_deadline"] - state["call_started"] >= 3.0 + 2.0
    assert state["understood_at"] >= off - 1.0


def test_the_device_ends_it_by_wake_word_or_button(call):
    call.heard[:] = ["حكي"]
    room = _Room([(1.0, 1.5, "voice"), (3.0, 3.2, '{"type":"listen_end","by":"wake"}')], hangup=6.0)
    gemini = _Gemini()
    call.run(room, gemini)
    (off,) = room.at(type="mode", mode="talk")
    assert 3.0 <= off - room.t0 < 4.5
    assert gemini.texts and gemini.texts[0][1].startswith("[خلص وضع الاستماع")


def test_ten_quiet_minutes_cue_save_and_close(call, monkeypatch):
    monkeypatch.setattr(call.listen, "IDLE_S", 1.5)
    call.heard[:] = ["سلّم المشروع الخميس"]
    room = _Room([(1.0, 2.0, "voice")], hangup=12.0)
    call.run(room, _Gemini())
    cue = room.at(type="listen_cue")
    idle = room.at(type="error", msg="listen_idle")
    assert cue and idle and cue[0] < idle[0]
    assert idle[0] - room.t0 < 8, "the call stayed open after the quiet"
    (row,) = _rows(call.db)
    assert row["status"] == "saved"
    (note,) = _notes(call.db)
    assert note["data"]["source"] == "listen" and note["data"]["tasks_suggested"] == 1
    # The tasks are suggested, never added.
    assert call.db["sandy_items"].count_documents({"list": "tasks"}) == 0


def test_gemini_dropping_as_he_ends_it_still_brings_her_back(call, monkeypatch):
    """The last words take a second to write; the connection lost meanwhile left the device in
    listening mode for the rest of the call, and him never asked what to keep."""
    said, sessions = threading.Event(), []
    real_begin = call.listen.Listening.begin
    monkeypatch.setattr(call.listen.Listening, "begin",
                        lambda self, now: (sessions.append(self), real_begin(self, now))[1])

    def slow(parts, hint=""):
        said.set()
        time.sleep(3)
        return ["التسليم الخميس"], {}
    monkeypatch.setattr("app.integrations.gemini_stt.transcribe", slow)

    class _Drops(_Gemini):
        async def receive(self):
            first = self._first
            async for r in super().receive():
                yield r
            if first:
                yield NS(server_content=None, go_away=None, tool_call=None,
                         session_resumption_update=NS(resumable=True, new_handle="h1"))
                while not said.is_set() or sessions[0].phase == call.listen.LISTENING:
                    await asyncio.sleep(0.05)
                raise ConnectionError("1011")
    room = _Room([(2.5, 3.1, "voice"), (4.5, 4.7, '{"type":"listen_end","by":"button"}')], hangup=11.0)
    gemini = _Drops()
    call.run(room, gemini)
    assert room.at(type="mode", mode="talk")
    assert [t for _at, t in gemini.texts if t.startswith("[خلص وضع الاستماع")]


def test_two_hours_ask_whether_to_go_on_and_stop_writing(call, monkeypatch):
    monkeypatch.setattr(call.listen, "MAX_S", 1.5)
    room = _Room([(0.8, 1.2, "voice")], hangup=5.0)
    gemini = _Gemini()
    call.run(room, gemini)
    (off,) = room.at(type="mode", mode="talk")
    assert gemini.texts[0][1].startswith("[صار ساعتين")


def test_a_call_that_ends_mid_listening_keeps_its_note(call):
    call.heard[:] = ["التسليم الخميس"]
    room = _Room([(1.0, 1.6, "voice")], hangup=3.5)
    call.run(room, _Gemini())
    assert not room.at(type="mode", mode="talk")
    (row,) = _rows(call.db)
    assert row["status"] == "saved" and _notes(call.db)


def test_the_minutes_listened_are_not_the_calls(call):
    call.heard[:] = ["حكي", "خلصت"]
    room = _Room([(1.0, 1.5, "voice"), (4.0, 4.5, "voice")], hangup=6.5)
    call.run(room, _Gemini())
    (voice,), (heard,) = call.seconds["voice"], call.seconds["listen"]
    assert heard > 2.5 and voice < 6.5 - 2.5


def test_no_switch_no_caps_no_tool(call, monkeypatch):
    from app.api.voice_ws import _config, handshake, session as sess
    from app.api.voice_ws.tools import _build_live_tools
    from google.genai import types

    def names(**kw):
        return [d.name for t in _build_live_tools(types, user_id="u1", **kw) for d in t.function_declarations]
    assert "listen_start" in names(listen=True) and "listen_start" not in names()
    assert sess._listen_allowed("u1", _config._ROBOT_CHANNEL)
    handshake._caps_var.set(())
    assert not sess._listen_allowed("u1", _config._ROBOT_CHANNEL), "an old board was offered it"
    assert sess._listen_allowed("u1", _config._APP_CHANNEL)
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert not sess._listen_allowed("u1", _config._APP_CHANNEL)
    handshake._caps_var.set(("listen",))


def test_a_stranger_cannot_start_it_when_the_voice_gate_is_on(call, monkeypatch):
    fake_in_call(monkeypatch, "speaker_gate", lambda who, channel: True)
    fake_in_call(monkeypatch, "_verify_owner", lambda pcm, uid: False)
    room = _Room([], hangup=2.0)
    gemini = _Gemini()
    call.run(room, gemini)
    assert not room.at(type="mode", mode="listen")
    assert not _rows(call.db)
    assert "مين معي" in gemini.tool_answers[0].response["output"]


# ── The device side alone: a listening turn opens nothing on Live, across a GoAway ──

class _Session:
    def __init__(self):
        self.sent = []

    async def send_realtime_input(self, **kw):
        self.sent.append(next(iter(kw)))


class _Reader:
    dropped = 0
    barged_at = None

    def __init__(self, chunks):
        self._chunks = chunks

    def pending(self):
        return 0

    async def frames(self):
        for c in self._chunks:
            yield c


def test_ten_questions_to_her_while_listening_reach_nothing(monkeypatch):
    from app.api.voice_ws import listen
    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    got = []
    lis = listen.Listening("u1", "s1", "ar", now=time.monotonic())
    lis.begin(time.monotonic())
    monkeypatch.setattr(lis, "utterance", lambda pcm, ms, now: got.append(len(pcm)))
    state = {"listen": lis}
    talk = ([QUIET] * 6 + [VOICE] * 20 + [QUIET] * 30) * 10
    for bridge in range(2):       # a GoAway reconnect is a new bridge on the same state
        session = _Session()
        asyncio.run(_device_to_live(_Reader(talk), session, _RecentAudio(), verify=True,
                                    live_state=state))
        assert session.sent == [], session.sent[:5]
    assert len(got) == 20 and all(n > 0 for n in got)
    assert not state.get("near_levels"), "other people's voices taught his level"


def test_what_was_being_said_when_the_line_went_is_kept(monkeypatch):
    from app.api.voice_ws import listen
    from app.api.voice_ws.speaker import _RecentAudio
    from app.api.voice_ws.turn_detector import _device_to_live

    got = []
    lis = listen.Listening("u1", "s1", "ar", now=time.monotonic())
    lis.begin(time.monotonic())
    monkeypatch.setattr(lis, "utterance", lambda pcm, ms, now: got.append(len(pcm)))
    asyncio.run(_device_to_live(_Reader([QUIET] * 6 + [VOICE] * 20), _Session(), _RecentAudio(),
                                verify=True, live_state={"listen": lis}))
    assert len(got) == 1 and got[0] > 0


def test_outside_listening_the_same_room_opens_turns_as_before():
    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    session = _Session()
    talk = [QUIET] * 6 + [VOICE] * 20 + [QUIET] * 30
    asyncio.run(_device_to_live(_Reader(talk), session, _RecentAudio(), verify=False,
                                live_state={}))
    assert session.sent.count("activity_start") == 1 and session.sent.count("activity_end") == 1


def test_khalast_said_over_her_one_word_reaches_the_transcriber(monkeypatch):
    """He spoke over «ماشي، بسمعك»: his turn opened for Live, listening began under it, and
    her answer to it was never played. Its words go to the transcriber, so «خلصت» said then
    still ends listening."""
    from app.api.voice_ws import listen
    from app.api.voice_ws.turn_detector import _device_to_live
    from app.api.voice_ws.speaker import _RecentAudio

    got = []
    lis = listen.Listening("u1", "s1", "ar", now=time.monotonic())
    monkeypatch.setattr(lis, "utterance", lambda pcm, ms, now: got.append(len(pcm)))
    state = {"listen": lis}

    class _Begins(_Reader):
        async def frames(self):
            for i, c in enumerate(self._chunks):
                if i == 12:
                    lis.begin(time.monotonic())   # her word ended mid-turn
                yield c

    session = _Session()
    talk = [QUIET] * 6 + [VOICE] * 20 + [QUIET] * 30
    asyncio.run(_device_to_live(_Begins(talk), session, _RecentAudio(), verify=False,
                                live_state=state))
    assert session.sent.count("activity_start") == 1
    assert got and got[0] > 0, "the words said over her word reached no one"


# December audit B4-13: one database error lost the batch with no word of it, and one at the end
# left the robot on its listening screen.

def test_a_database_error_loses_no_words_and_never_holds_the_call(call, monkeypatch):
    from pymongo.errors import AutoReconnect

    from app.features import listen_store
    real_append, real_end, broke = listen_store.append, listen_store.end, []

    def append(listen_id, n, lines):
        if n == 0 and len(broke) < 1:
            broke.append("append")
            raise AutoReconnect("blip")
        return real_append(listen_id, n, lines)

    def end(listen_id, seconds):
        if "end" not in broke:
            broke.append("end")
            raise AutoReconnect("blip")
        return real_end(listen_id, seconds)
    monkeypatch.setattr(listen_store, "append", append)
    monkeypatch.setattr(listen_store, "end", end)
    call.heard[:] = ["أول كلام", "خلصت"]
    room = _Room([(1.0, 2.0, "voice"), (4.0, 4.6, "voice")], hangup=8.0)
    gemini = _Gemini()
    call.run(room, gemini)
    assert broke == ["append", "end"]
    assert room.at(type="mode", mode="talk") and gemini.texts      # she is back, and asks him
    [row] = _rows(call.db)
    assert listen_store.lines(row) == ["أول كلام", "خلصت"] and row["status"] == "saved"


def test_a_part_never_transcribed_is_said_to_be_missing(call, monkeypatch):
    import asyncio as aio

    from app.brain import lang
    from app.features import listen_store
    from app.utils.user_profiles import active_user_profile_context, as_user
    release = threading.Event()
    monkeypatch.setattr("app.integrations.gemini_stt.transcribe",
                        lambda parts, hint="": release.wait(5) and (["كلام"], {}))
    with active_user_profile_context(as_user("u1")):
        sid = listen_store.open_session("robot", "ar")

    async def main():
        lis = call.listen.Listening("u1", sid, "ar", now=0.0)
        for i in range(3):                  # two run at once; the third's turn never comes
            lis.utterance(b"\x01\x00", 1000, 1.0)
            lis.flush()
        await aio.sleep(0.1)
        await lis.drain(timeout=0.2)
        release.set()
        await lis.drain(timeout=3)
        await aio.get_running_loop().run_in_executor(None, lis.end_in_store, 1.0)
    aio.run(main())
    with active_user_profile_context(as_user("u1")), lang.using("ar"):
        assert listen_store.lines(listen_store.get(sid)) == ["كلام", "كلام", lang.say("listen_segment_lost")]

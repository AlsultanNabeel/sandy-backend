"""The relay from Gemini to the device: tools beside it, barge-in, pacing, GoAway, and the
bridge's answer when Gemini's side breaks (resume, unpin, or tell the device why).

Real `_live_to_device` / `_live_session`, fake socket and fake Gemini. No network.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest


import mongomock  # noqa: E402

from call_source import fake_in_call

from app import db as appdb  # noqa: E402
from app.api.voice_ws import carried, handshake, live_dial, live_relay, memory, playback, session as sess, tool_rounds  # noqa: E402
from app.api.voice_ws.speaker import _RecentAudio  # noqa: E402

PCM = "audio/pcm;rate=24000"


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


def _audio(data: bytes, mime=PCM):
    return _content(model_turn=NS(parts=[NS(inline_data=NS(data=data, mime_type=mime),
                                            text=None)]))


def _calls(*pairs):
    return _msg(tool_call=NS(function_calls=[NS(id=i, name=n, args={}) for i, n in pairs]))


class _Closed(Exception):
    """A clean close from Gemini (what genai raises for 1000)."""
    code = 1000


class _ApiError(Exception):
    def __init__(self, code, text):
        super().__init__(f"{code} None. {text}")
        self.code = code


class _Gemini:
    """Plays `script` (messages, callables, or awaitables) once; then a clean close."""

    def __init__(self, script):
        self.script = script
        self.answers = []
        self.log = []
        self.answered = asyncio.Event()

    async def send_tool_response(self, function_responses):
        self.log.append("answered")
        self.answers.extend(function_responses)
        self.answered.set()

    async def send_client_content(self, **kw):
        return None

    async def send_realtime_input(self, **kw):
        return None

    async def receive(self):
        script, self.script = self.script, []
        if not script:
            raise _Closed("1000 None.")
        for step in script:
            if callable(step):
                out = step(self)
                if asyncio.iscoroutine(out):
                    await out
                continue
            if isinstance(step, BaseException):
                raise step
            yield step


class _Ws:
    def __init__(self):
        self.sent = []

    def send(self, data):
        self.sent.append(data)

    def audio(self):
        return [d for d in self.sent if isinstance(d, (bytes, bytearray))]

    def frames(self):
        return [json.loads(d) for d in self.sent if isinstance(d, str)]


async def alone(ws, gemini, state, reader=None):
    """The relay with no call around it: what the call would carry is made and closed here."""
    state["carried"] = carried._Carried()
    try:
        await live_relay._live_to_device(ws, gemini, _RecentAudio(), state, reader=reader)
    finally:
        state["carried"].close()


def _relay(gemini, state=None, reader=None):
    ws = _Ws()
    state = {} if state is None else state
    asyncio.run(alone(ws, gemini, state, reader))
    return ws, state


@pytest.fixture
def tools(monkeypatch):
    """`hang` never answers in time; `quick` answers after 0.3 s."""
    def dispatch(name, *a):
        time.sleep(2 if name == "hang" else 0.3)
        return {"ok": True, "reply": f"{name} done"}
    monkeypatch.setattr(tool_rounds, "_dispatch_tool", dispatch)
    fake_in_call(monkeypatch, "TOOL_TIMEOUT_S", 0.5)


# ── Tools ──

def test_a_hanging_tool_is_answered_as_timed_out_and_the_relay_keeps_reading(tools):
    def pulled(g):
        g.log.append("read on")
    gemini = _Gemini([_calls(("1", "hang"), ("2", "quick"), ("3", "quick")),
                      _content(output_transcription=NS(text="لحظة")), pulled,
                      lambda g: g.answered.wait(), _content(turn_complete=True)])
    started = time.monotonic()
    _relay(gemini)
    took = time.monotonic() - started
    assert gemini.log[0] == "read on", "the relay waited on the tools before reading on"
    answers = {a.id: a.response["output"] for a in gemini.answers}
    assert answers["1"] == tool_rounds._TOOL_TIMED_OUT
    assert answers["2"] == answers["3"] == "quick done"
    assert took < 1.5, f"the calls ran one after another ({took:.1f}s)"


def test_on_a_call_a_read_and_a_change_keep_their_order(monkeypatch):
    """«The sum, change this, the sum again»: side by side, both sums could miss the change."""
    log = []

    def dispatch(name, *a):
        time.sleep(0.15 if name in ("table_rows_update", "web_search") else 0.01)
        log.append(name)
        return {"ok": True, "reply": "done"}
    monkeypatch.setattr(tool_rounds, "_dispatch_tool", dispatch)
    gemini = _Gemini([_calls(("1", "table_query"), ("2", "table_rows_update"), ("3", "table_query")),
                      lambda g: g.answered.wait(), _content(turn_complete=True)])
    _relay(gemini)
    assert log == ["table_query", "table_rows_update", "table_query"]
    assert [a.id for a in gemini.answers] == ["1", "2", "3"]


def test_a_tool_is_handed_his_words_heard_so_far(monkeypatch):
    heard = []

    def dispatch(name, args, user_id, turn, trace, language, channel, browsed, words):
        heard.append(words)
        return {"ok": True, "reply": "done"}
    monkeypatch.setattr(tool_rounds, "_dispatch_tool", dispatch)
    gemini = _Gemini([_content(input_transcription=NS(text="احذفي مهارة")),
                      _content(input_transcription=NS(text=" الملخص")),
                      _calls(("1", "skill_delete")), lambda g: g.answered.wait(),
                      _content(turn_complete=True)])
    _relay(gemini)
    assert heard == ["احذفي مهارة الملخص"]


def test_a_cancelled_call_s_answer_is_never_sent(tools):
    gemini = _Gemini([_calls(("7", "quick")),
                      _msg(tool_call_cancellation=NS(ids=["7"])),
                      lambda g: asyncio.sleep(0.6), _content(turn_complete=True)])
    _relay(gemini)
    assert gemini.answers == [], "Gemini was answered for a call it took back"


def test_a_call_taken_back_after_it_ran_is_told_to_her_not_lost(tools):
    """A task made, then Gemini took the call back when his turn opened: she is told it ran
    (no reply of its own), so she neither says nothing nor makes it twice."""
    told = []

    class _G(_Gemini):
        async def send_client_content(self, turns, turn_complete=True):
            told.append((turns[0].parts[0].text, turn_complete))

    gemini = _G([_calls(("7", "task_create")),
                 _msg(tool_call_cancellation=NS(ids=["7"])),
                 lambda g: asyncio.sleep(0.6), _content(turn_complete=True)])
    _, state = _relay(gemini)
    assert gemini.answers == []
    assert told and "task_create: task_create done" in told[0][0] and told[0][1] is False
    assert not state.get("tools_out")


def test_a_tool_round_is_out_while_it_runs(tools):
    seen = []

    def watch(g):
        seen.append(g.state.get("tools_out"))
    gemini = _Gemini([_calls(("1", "quick")), lambda g: asyncio.sleep(0.1), watch,
                      lambda g: g.answered.wait(), _content(turn_complete=True)])
    state: dict = {}
    gemini.state = state
    _relay(gemini, state)
    assert seen == [1] and state["tools_out"] == 0


# ── What she shows on the screen ──

def test_the_app_is_told_the_mood_of_her_reply():
    ws, _ = _relay(_Gemini([_content(output_transcription=NS(text="ألف مبروك!")), _content(turn_complete=True),
                            _content(output_transcription=NS(text="تمام")), _content(turn_complete=True),
                            _content(turn_complete=True)]))
    assert ws.frames() == [{"type": "end_turn", "mood": "big_happy"}, {"type": "end_turn", "mood": "happy"},
                           {"type": "end_turn"}]


def test_a_reminder_made_is_a_scene_after_her_reply_and_once(tools):
    ws, _ = _relay(_Gemini([_calls(("1", "schedule")), lambda g: g.answered.wait(),
                            _content(output_transcription=NS(text="بذكّرك الساعة خمسة")),
                            _content(turn_complete=True),
                            _content(output_transcription=NS(text="ولا يهمك")), _content(turn_complete=True)]))
    assert ws.frames() == [{"type": "working"}, {"type": "end_turn", "mood": "happy", "scene": "reminder_added"},
                           {"type": "end_turn", "mood": "happy"}]


def test_a_reminder_that_was_not_made_is_no_scene(monkeypatch):
    monkeypatch.setattr(tool_rounds, "_dispatch_tool", lambda *a: {"ok": False, "reply": "إيمتى؟"})
    ws, _ = _relay(_Gemini([_calls(("1", "schedule")), lambda g: g.answered.wait(),
                            _content(output_transcription=NS(text="إيمتى؟")), _content(turn_complete=True)]))
    assert "scene" not in ws.frames()[-1]


def test_she_looks_for_it_while_a_search_runs(tools):
    ws, _ = _relay(_Gemini([_calls(("1", "web_search")), lambda g: g.answered.wait(),
                            _content(turn_complete=True)]))
    assert ws.frames()[0] == {"type": "working", "scene": "searching"}


def test_every_scene_is_in_the_app_s_table():
    from app.api.voice_ws import scenes
    table = Path(__file__).resolve().parent.parent / "ios" / "SandyApp" / "Resources" / "sandy_poses.json"
    known = json.loads(table.read_text(encoding="utf-8"))["scenes"]
    assert {scenes.SEARCHING, scenes.REMINDER_ADDED, scenes.REMINDER_DONE} <= set(known)
    assert scenes.of_done("list_update", {"done": True}) == scenes.REMINDER_DONE
    assert scenes.of_done("list_update", {"done": False}) == scenes.of_done("list_update", {"text": "x"}) == ""


# ── Gemini's side breaking ──

def test_a_receive_failure_is_handed_to_the_bridge():
    err = _ApiError(1011, "Internal error encountered.")
    _, state = _relay(_Gemini([err]))
    assert state["failure"] is err


def test_a_clean_close_is_no_failure():
    _, state = _relay(_Gemini([_content(turn_complete=True)]))
    assert "failure" not in state


# ── Barge-in ──

class _Reader:
    on_barge = None


def test_barge_in_cuts_her_reply_at_once_and_it_never_resumes():
    reader = _Reader()
    a, b, c = b"\x01\x00" * 100, b"\x02\x00" * 100, b"\x03\x00" * 100
    gemini = _Gemini([_audio(a), lambda g: reader.on_barge(), lambda g: asyncio.sleep(0.05),
                      _audio(b),                                  # the old reply goes on
                      _content(interrupted=True),                 # Gemini cut it too
                      _audio(c), _content(turn_complete=True)])   # her answer to him
    ws, _ = _relay(gemini, reader=reader)
    assert ws.audio() == [a, c], "stale audio reached the robot after its barge_in"
    kinds = [f["type"] for f in ws.frames()]
    assert kinds.count("interrupted") == 1
    assert ws.sent.index(a) < ws.sent.index(json.dumps({"type": "interrupted"})) < ws.sent.index(c)
    assert reader.on_barge is None, "the hook outlived its relay"


def test_barge_in_opens_his_turn_on_the_next_frame():
    """No voiced bar of ours: the robot is sure, and Gemini must stop at once."""
    from app.api.voice_ws.turn_detector import _device_to_live

    class _Session:
        def __init__(self):
            self.order = []

        async def send_realtime_input(self, **kw):
            self.order.append("start" if "activity_start" in kw else
                              "end" if "activity_end" in kw else "audio")

    class _Frames:
        dropped = 0

        def __init__(self):
            self.barged_at = None

        def pending(self):
            return 0

        async def frames(self):
            for _ in range(8):                      # the room, quiet
                yield b"\x05\x00" * 640
            self.barged_at = time.monotonic()
            yield b"\x05\x00" * 640                 # one quiet frame: still his turn

    session = _Session()
    asyncio.run(_device_to_live(_Frames(), session, _RecentAudio(), verify=False,
                                live_state={"replying": True}))
    assert session.order[:2] == ["start", "audio"], session.order


# ── Pacing and type ──

def test_her_audio_never_runs_far_ahead_of_the_robot(monkeypatch):
    monkeypatch.setattr(playback, "_OUT_AHEAD_MAX_S", 0.2)
    chunk = b"\x00\x00" * 4800                       # 0.2 s at 24 kHz
    started = time.monotonic()
    ws, _ = _relay(_Gemini([_audio(chunk) for _ in range(6)] + [_content(turn_complete=True)]))
    took = time.monotonic() - started
    assert len(ws.audio()) == 6
    assert took >= 0.8, f"1.2 s of audio went out in {took:.2f}s"


def test_each_reply_logs_how_far_ahead_of_playback_it_went(monkeypatch, caplog):
    """23 Dec 2026, choppy sound on the robot with her audio leaving cleanly: each reply now says
    how far ahead of the device's playback its audio went (the least, after its first piece,
    and the most) and how often the device would have run dry, on the server's own clock."""
    monkeypatch.setattr(playback, "_OUT_AHEAD_MAX_S", 0.3)
    chunk = b"\x00\x00" * 4800                       # 0.2 s at 24 kHz
    with caplog.at_level("INFO", logger=sess.logger.name):
        _relay(_Gemini([_audio(chunk) for _ in range(4)] + [_content(turn_complete=True)]))
    lines = [r.getMessage() for r in caplog.records if "ahead of playback" in r.getMessage()]
    assert len(lines) == 1, lines
    m = re.search(r"least ([\d.]+)s, most ([\d.]+)s, ran dry (\d+) times, (\d+) pieces", lines[0])
    assert m, lines[0]
    least, most, dry, pieces = float(m[1]), float(m[2]), int(m[3]), int(m[4])
    assert pieces == 4 and dry == 0
    assert 0.0 < least <= most <= 0.3 + 0.05


def test_the_pace_of_a_reply_is_counted_from_its_second_piece():
    stats = playback._pace_stats()
    playback._pace_note(stats, 0.0, ran_dry=False)       # the first piece: nothing queued yet
    playback._pace_note(stats, 0.15, ran_dry=False)
    playback._pace_note(stats, 0.0, ran_dry=True)        # the device ran out before this one
    assert (stats["least"], stats["most"], stats["dry"], stats["n"]) == (0.0, 0.15, 1, 3)
    assert "ran dry 1 times, 3 pieces" in playback._pace_line(stats)
    assert playback._pace_line(playback._pace_stats()) is None


def test_audio_that_is_not_24_khz_pcm_is_skipped():
    good, bad = b"\x01\x00" * 10, b"\x02\x00" * 10
    ws, _ = _relay(_Gemini([_audio(bad, "audio/wav"), _audio(bad, "audio/pcm;rate=16000"),
                            _audio(good), _audio(good, "audio/pcm"),
                            _content(turn_complete=True)]))
    assert ws.audio() == [good, good]


# ── GoAway ──

def test_a_goaway_mid_reply_lets_the_turn_finish():
    a, b = b"\x01\x00" * 10, b"\x02\x00" * 10
    after = []
    gemini = _Gemini([_audio(a), _msg(go_away=NS(time_left="5s")), _audio(b),
                      _content(turn_complete=True), lambda g: after.append(1),
                      _audio(b"\x09\x00")])
    ws, state = _relay(gemini)
    assert ws.audio() == [a, b], "the reply was cut at the GoAway"
    assert any(f["type"] == "end_turn" for f in ws.frames())
    assert state["goaway"] and not after, "kept reading past the turn it waited for"


def test_a_goaway_with_nothing_under_way_reconnects_at_once():
    ws, state = _relay(_Gemini([_msg(go_away=NS(time_left="30s")), _audio(b"\x01\x00")]))
    assert state["goaway"] and not ws.audio()


def test_a_turn_that_outlasts_the_goaway_is_left():
    gemini = _Gemini([_audio(b"\x01\x00"), _msg(go_away=NS(time_left="1.3s")),
                      lambda g: asyncio.sleep(30)])
    started = time.monotonic()
    _relay(gemini)
    assert time.monotonic() - started < 2


def test_a_goaway_never_drops_a_tool_answer_still_on_its_way(tools):
    """Cancelling the round there meant the resumed session never got its FunctionResponse."""
    gemini = _Gemini([_calls(("1", "quick")), _msg(go_away=NS(time_left="1s")),
                      lambda g: g.answered.wait(), _content(turn_complete=True)])
    _relay(gemini)
    assert [a.response["output"] for a in gemini.answers] == ["quick done"]


def test_a_goaway_turn_is_not_over_while_its_tools_run(tools):
    gemini = _Gemini([_calls(("1", "quick")), _msg(go_away=NS(time_left="5s")),
                      _content(turn_complete=True),        # her «لحظة» before the answer
                      lambda g: g.answered.wait(), _content(turn_complete=True)])
    _relay(gemini)
    assert [a.response["output"] for a in gemini.answers] == ["quick done"]


# ── The bridge: resume, refuse, keep the handle ──

class _Socket:
    environ: dict = {}

    def __init__(self, reads=None):
        self.sent = []
        self.reads = 0
        self.limit = reads

    def receive(self, timeout=None):
        self.reads += 1
        if self.limit is not None and self.reads > self.limit:
            raise ConnectionError("closed")
        time.sleep(0.04)
        return b"\x00\x00" * 640

    def send(self, data):
        self.sent.append(data)

    def errors(self):
        return [json.loads(d).get("msg") for d in self.sent
                if isinstance(d, str) and '"error"' in d]


class _Manager:
    async def __aexit__(self, *a):
        return None


def _handle(h):
    return _msg(session_resumption_update=NS(resumable=True, new_handle=h))


@pytest.fixture
def bridge(monkeypatch):
    monkeypatch.setattr("app.config.GEMINI_API_KEY", "test-key", raising=False)
    for name, fake in (("_build_cached_instruction", lambda who, channel=None: "x"),
                       ("resolve_speaker_label", lambda who: ""),
                       ("load_recent_turns", lambda who: []),
                       ("speaker_gate", lambda who, channel: False),
                       ("session_context_for", lambda *a: ""),
                       ("remember_live_model", lambda name: None),
                       ("voice_seconds_left", lambda who: 3600.0),
                       ("add_voice_seconds", lambda who, s: None)):
        fake_in_call(monkeypatch, name, fake)
    monkeypatch.setattr(sess, "_CALL_IDLE_S", 0.8)
    monkeypatch.setattr(sess, "_RESUME_BACKOFF_S", 0.01)
    # A dropped call's handle is kept in the database both workers share (`resume`).
    appdb.configure(mongomock.MongoClient().db)
    forgotten = []
    monkeypatch.setattr(sess, "forget_live_model", forgotten.append)
    memory.set_voice_identity("u1")

    def run(sessions, ws=None, device=""):
        handles = []

        async def _open(client, config, only=""):
            handles.append(config.session_resumption.handle)
            nxt = sessions.pop(0)
            if isinstance(nxt, BaseException):     # this dial fails
                return None, None, "", nxt
            return _Manager(), nxt, "fake-live", None
        monkeypatch.setattr(sess, "_open_live_session", _open)
        ws = ws or _Socket()

        async def main():
            handshake._device_var.set(device)
            await asyncio.wait_for(sess._live_session(ws, "test"), 10)
        asyncio.run(main())
        return ws, handles, forgotten
    yield run
    memory.set_voice_identity("")
    appdb.reset()


def _blocks():
    return _Gemini([lambda g: asyncio.sleep(3600)])


def test_a_drop_with_a_resumable_session_is_resumed(bridge):
    ws, handles, _ = bridge([_Gemini([_handle("h1"), _ApiError(1011, "Internal error")]),
                             _blocks()])
    assert handles == [None, "h1"]
    assert ws.errors() == ["call_idle"], "the drop ended the call"


def test_a_drop_with_no_handle_tells_the_device(bridge):
    ws, handles, _ = bridge([_Gemini([_ApiError(1011, "Internal error")])])
    assert handles == [None] and ws.errors() == ["live_error"]


def test_quota_mid_call_is_its_own_error_and_not_retried(bridge):
    ws, handles, _ = bridge([_Gemini([_handle("h1"), _ApiError(1011, "RESOURCE_EXHAUSTED")])])
    assert handles == [None] and ws.errors() == ["live_quota"]


def test_a_model_refusing_audio_mid_call_is_unpinned(bridge):
    ws, _, forgotten = bridge([_Gemini([_ApiError(1007, "CONTENT_TYPE_AUDIO is not supported")])])
    assert forgotten == ["fake-live"] and ws.errors() == ["live_error"]


def test_resume_gives_up_after_its_retries(bridge):
    sessions = [_Gemini([_handle("h1"), _ApiError(1011, "x")]) for _ in range(5)]
    ws, handles, _ = bridge(sessions)
    assert len(handles) == 1 + sess._RESUME_RETRIES and ws.errors() == ["live_error"]


def test_a_resume_dial_that_fails_is_retried_not_the_end_of_the_call(bridge):
    ws, handles, _ = bridge([_Gemini([_handle("h1"), _ApiError(1011, "Internal error")]),
                             ConnectionResetError("reset"), _blocks()])
    assert handles == [None, "h1", "h1"]
    assert ws.errors() == ["call_idle"], "one failed reconnect dial ended the call"


def test_failed_resume_dials_count_against_the_retries(bridge):
    sessions = [_Gemini([_handle("h1"), _ApiError(1011, "x")])] + [
        ConnectionResetError("reset") for _ in range(5)]
    ws, handles, _ = bridge(sessions)
    assert len(handles) == 1 + sess._RESUME_RETRIES and ws.errors() == ["live_model_unavailable"]


def test_a_board_back_within_its_grace_takes_up_the_session_it_left(bridge):
    gone = _Socket(reads=4)
    _, first, _ = bridge([_Gemini([_handle("h9"), lambda g: asyncio.sleep(3600)])],
                         ws=gone, device="8421")
    assert first == [None]
    # Kept where the other worker finds it too, not in this process.
    assert appdb.get_db()["sandy_voice_resume"].find_one({"_id": "u1:8421"})["handle"] == "h9"
    ws, again, _ = bridge([_blocks()], device="8421")
    assert again == ["h9"], "the reconnect opened a fresh Gemini session"
    _, other, _ = bridge([_blocks()], device="7777")
    assert other == [None], "another board was handed this one's session"


def test_a_stale_kept_handle_falls_back_to_a_fresh_session(bridge, monkeypatch):
    from app.api.voice_ws import resume
    assert resume.keep("u1", "8421", "old", "fake-live")
    handles = []

    async def _open(client, config, only=""):
        handles.append(config.session_resumption.handle)
        if config.session_resumption.handle:
            return None, None, "", RuntimeError("1008 session not found")
        return _Manager(), _blocks(), "fake-live", None

    monkeypatch.setattr(sess, "_open_live_session", _open)

    async def main():
        handshake._device_var.set("8421")
        await asyncio.wait_for(sess._live_session(_Socket(), "test"), 10)
    asyncio.run(main())
    assert handles == ["old", None]


def test_barge_in_before_any_reply_cuts_nothing():
    """He spoke while she was quiet: his turn opens, and her answer to it must play."""
    reader = _Reader()
    a = b"\x01\x00" * 100
    ws, _ = _relay(_Gemini([lambda g: reader.on_barge(), _audio(a),
                            _content(turn_complete=True)]), reader=reader)
    assert ws.audio() == [a]


def test_a_tool_that_raises_is_answered_as_failed(monkeypatch):
    def boom(*a):
        raise RuntimeError("db down")
    monkeypatch.setattr(tool_rounds, "_dispatch_tool", boom)
    gemini = _Gemini([_calls(("1", "list_add")), lambda g: g.answered.wait(),
                      _content(turn_complete=True)])
    _relay(gemini)
    assert [a.id for a in gemini.answers] == ["1"]
    assert "list_add" in gemini.answers[0].response["output"]


def test_cancelling_the_call_is_not_swallowed_by_its_bridge(bridge, monkeypatch):
    """The call cancelled while its bridge waited on a side to wind down carried on as if
    nothing happened: a server stopping, or a caller's timeout, could not end it."""
    class _SlowToLeave(_Gemini):
        async def receive(self):
            try:
                await asyncio.sleep(3600)
            finally:
                await asyncio.sleep(0.6)        # winding down when the call is cancelled
            yield None

    async def _open(client, config, only=""):
        return _Manager(), _SlowToLeave([]), "fake-live", None
    monkeypatch.setattr(sess, "_open_live_session", _open)
    monkeypatch.setattr(sess, "_CALL_IDLE_S", 30.0)

    async def main():
        task = asyncio.ensure_future(sess._live_session(_Socket(reads=3), "test"))
        await asyncio.sleep(0.5)                # the device is gone; the bridge winds down
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 3)
    asyncio.run(main())


def test_a_resume_dials_the_model_its_handle_was_made_on(bridge, monkeypatch):
    """The board's resume and a drop's resume both go to the handle's own model, never a walk."""
    from app.api.voice_ws import resume
    assert resume.keep("u1", "8421", "kept", "m-made-it")
    dials = []
    sessions = [_Gemini([_handle("h2"), _ApiError(1011, "Internal error")]), _blocks()]

    async def _open(client, config, only=""):
        dials.append((config.session_resumption.handle, only))
        return _Manager(), sessions.pop(0), only or "fake-live", None

    monkeypatch.setattr(sess, "_open_live_session", _open)

    async def main():
        handshake._device_var.set("8421")
        await asyncio.wait_for(sess._live_session(_Socket(), "test"), 10)
    asyncio.run(main())
    assert dials == [("kept", "m-made-it"), ("h2", "m-made-it")]


class _Listed:
    def __init__(self, name):
        self.name, self.supported_actions = f"models/{name}", ["bidiGenerateContent"]


class _HeldLive:
    """Gemini as on 23 Dec 2026: the handle's model refuses it while the board's old call still
    holds the session, no other model takes the handle, and the listing's last model answers
    with a quota."""

    def __init__(self, held_for):
        self.held, self.opened = held_for, []

    def connect(self, *, model, config=None):
        handle = config.session_resumption.handle if config is not None else None
        live = self

        @contextlib.asynccontextmanager
        async def _cm():
            live.opened.append((model, handle))
            if model == "gemini-robotics-live":
                raise _ApiError(1011, "You exceeded your current quota")
            if model != "gemini-3.8-live":
                raise _ApiError(1008, "invalid session handle")
            if handle and live.held > 0:
                live.held -= 1
                raise _ApiError(1008, "session is already connected to an existing client")
            yield _blocks()
        return _cm()


def _held_call(monkeypatch, live, device="8421"):
    client = NS(aio=NS(live=live), models=NS(list=lambda: [
        _Listed(n) for n in ("gemini-live-transcribe", "gemini-live-translate",
                             "gemini-robotics-live")]))
    monkeypatch.setattr(sess, "_live_client", lambda key: client)
    monkeypatch.setattr(live_dial, "live_model_candidates", lambda: ("gemini-3.8-live", "gemini-2.5-x"))
    monkeypatch.setattr(live_dial, "pinned_live_model", lambda: "gemini-3.8-live")
    monkeypatch.setattr(live_dial, "_PROBE_SETTLE_S", 0)
    monkeypatch.setattr(sess, "_TAKEOVER_EVERY_S", 0.05)
    ws = _Socket()

    async def main():
        handshake._device_var.set(device)
        await asyncio.wait_for(sess._live_session(ws, "test"), 10)
    asyncio.run(main())
    return ws


def test_a_board_calling_back_while_its_old_call_holds_the_session_takes_it_up(bridge, monkeypatch):
    """The board's second call took the kept handle while its first call still held the session:
    it was told «server busy» (`live_quota`, from a model that cannot even hold a call)."""
    from app.api.voice_ws import resume
    assert resume.keep("u1", "8421", "kept", "gemini-3.8-live")
    live = _HeldLive(held_for=2)
    ws = _held_call(monkeypatch, live)
    assert ws.errors() == ["call_idle"], ws.errors()
    assert {m for m, _ in live.opened} == {"gemini-3.8-live"}, live.opened
    assert live.opened[-1] == ("gemini-3.8-live", "kept"), "the session was not taken up"


def test_a_drop_whose_handle_is_refused_opens_a_fresh_session(bridge):
    """It was dialled with the same handle three times and the call ended."""
    ws, handles, _ = bridge([_Gemini([_handle("h1"), _ApiError(1011, "Internal error")]),
                             _ApiError(1008, "invalid session handle"), _blocks()])
    assert handles == [None, "h1", None]
    assert ws.errors() == ["call_idle"]


def test_a_board_whose_kept_handle_is_stale_opens_a_fresh_session(bridge, monkeypatch):
    from app.api.voice_ws import resume
    assert resume.keep("u1", "8421", "stale", "gemini-3.8-live")

    class _Stale(_HeldLive):
        def connect(self, *, model, config=None):
            if config is not None and config.session_resumption.handle:
                self.opened.append((model, "stale"))

                @contextlib.asynccontextmanager
                async def _cm():
                    raise _ApiError(1008, "invalid session handle")
                    yield
                return _cm()
            return super().connect(model=model, config=config)
    live = _Stale(held_for=0)
    ws = _held_call(monkeypatch, live)
    assert ws.errors() == ["call_idle"], ws.errors()
    assert live.opened == [("gemini-3.8-live", "stale"), ("gemini-3.8-live", None)]


def test_a_real_quota_from_the_handle_s_model_still_says_so(bridge, monkeypatch):
    from app.api.voice_ws import resume
    assert resume.keep("u1", "8421", "kept", "gemini-3.8-live")

    class _Spent(_HeldLive):
        def connect(self, *, model, config=None):
            self.opened.append((model, config.session_resumption.handle))

            @contextlib.asynccontextmanager
            async def _cm():
                raise _ApiError(1011, "RESOURCE_EXHAUSTED: You exceeded your current quota")
                yield
            return _cm()
    live = _Spent(held_for=0)
    ws = _held_call(monkeypatch, live)
    assert ws.errors() == ["live_quota"]
    assert live.opened == [("gemini-3.8-live", "kept")], "a spent quota was dialled again"


def test_a_first_call_is_unchanged(bridge, monkeypatch):
    live = _HeldLive(held_for=0)
    ws = _held_call(monkeypatch, live)
    assert ws.errors() == ["call_idle"]
    assert live.opened == [("gemini-3.8-live", None)]

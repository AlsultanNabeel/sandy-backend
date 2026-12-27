"""Her replies spoken by the robot (`features/robot_voice`, 20 Dec 2026).

His switch is his from the app's button, the chat and a call; with it on, a chat reply is said by
the robot down its radio socket and still shows in the chat; with no robot that can speak, the
reply stays in the chat and says why. On the socket, her words play with a silence after them so
the robot's cushion lets their end out, a cut drops what the robot holds, the socket ends a
moment after the last word unless a call holds it, a station that starts takes the same socket
over, and over a playing station her words go in first. Nothing leaves this machine."""
from __future__ import annotations

from datetime import datetime, timezone
import json

import pytest
from brain_fakes import A, brain_db  # noqa: F401 (fixture)

from app.api.voice_ws import radio_relay as RR
from app.brain import tools
from app.brain.ctx import TurnCtx
from app.features import radio_store as R
from app.features import radio_stream
from app.features import robot_voice as V
from app.utils.user_profiles import active_user_profile_context
from accounts import agreed

WORDS = b"\x10\x00" * 960 * 5   # five chunks of her voice


@pytest.fixture()
def home(monkeypatch, brain_db):  # noqa: F811
    V._reset_for_tests()
    brain_db["sandy_users"].insert_many([agreed(_id="userA"), agreed(_id="userB")])
    opened = []
    monkeypatch.setattr(R, "open_on_robot", lambda node_id: opened.append(node_id) or True)
    brain_db.opened = opened
    # Asked in the background (`_ask_to_open`): here, at once.
    monkeypatch.setattr("app.utils.thread_pool.submit_soon",
                        lambda fn, *a, _label=None, **k: fn(*a, **k))
    yield brain_db
    V._reset_for_tests()


def _robot(db, user="userA", **over):
    db["sandy_nodes"].insert_one({"node_id": "n1", "user_id": user, "capabilities": ["radio"],
                                  "firmware_version": "0.13.0", "online": True,
                                  "last_seen": datetime.now(timezone.utc), **over})


def _talk(**args):
    with active_user_profile_context(A):
        return tools.execute("settings", args, TurnCtx(user_id="userA", message="x"))


# ── his switch ──

def test_the_switch_from_talk_and_its_status(home):
    _robot(home)
    assert _talk(action="set", reply_on_robot=True)["ok"]
    assert V.wanted("userA") and _talk(action="status")["reply_on_robot"] is True
    assert not V.wanted("userB")
    assert _talk(action="set", reply_on_robot=False)["ok"] and not V.wanted("userA")


@pytest.mark.parametrize("over,why", [({"online": False}, "offline"), ({"capabilities": []}, "old")])
def test_turned_on_with_no_robot_that_can_speak_she_says_so(home, over, why):
    _robot(home, **over)
    r = _talk(action="set", reply_on_robot=True)
    assert r["ok"] and r["robot_not_ready"] == why and r["reply"]
    assert V.wanted("userA")


def test_a_switch_that_is_not_a_yes_or_no_is_refused(home):
    assert not _talk(action="set", reply_on_robot="maybe")["ok"]
    assert not V.wanted("userA")


@pytest.fixture()
def client(monkeypatch, home):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr("app.brain.loop.run_turn", lambda message, **kw: {"final_response": "**هلا** فيك"})
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    said = []
    monkeypatch.setattr(V, "say", lambda uid, node, text, number=0: said.append((uid, node, text)) or True)
    # The speech is made in the background; here at once, or a busy pool races the assert.
    monkeypatch.setattr("app.utils.thread_pool.submit_soon",
                        lambda fn, *a, _label=None, **k: fn(*a, **k))
    monkeypatch.setattr("app.api.metering.voice_seconds_left", lambda uid: 60.0)
    home.said = said
    return create_app(mongo_db=home).test_client()


def _h(uid="userA"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def test_the_apps_button_reads_and_sets_the_switch(client, home):
    _robot(home)
    assert client.get("/api/robot-voice", headers=_h()).get_json() == {"on": False, "ready": False, "why": ""}
    assert client.post("/api/robot-voice", json={"on": True}, headers=_h()).get_json() == \
        {"on": True, "ready": True, "why": ""}
    assert client.post("/api/robot-voice", json={"on": "yes"}, headers=_h()).status_code == 400
    assert client.get("/api/robot-voice", headers=_h("userB")).get_json()["on"] is False


def test_a_chat_reply_is_said_on_the_robot_and_still_shown(client, home):
    _robot(home)
    assert "robot_voice" not in client.post("/api/agent", json={"message": "هلا"}, headers=_h()).get_json()
    assert home.said == []
    V.set_wanted("userA", True)
    r = client.post("/api/agent", json={"message": "هلا"}, headers=_h()).get_json()
    assert r["reply"] == "**هلا** فيك" and r["robot_voice"] == {"spoken": True}
    assert home.said == [("userA", "n1", "**هلا** فيك")]


def test_with_the_robot_offline_the_reply_stays_in_the_chat_and_says_why(client, home):
    _robot(home, online=False)
    V.set_wanted("userA", True)
    r = client.post("/api/agent", json={"message": "هلا"}, headers=_h()).get_json()
    assert r["reply"] and r["robot_voice"] == {"spoken": False, "why": "offline"}
    assert home.said == []


def test_a_robot_on_its_own_call_is_busy(client, home, monkeypatch):
    _robot(home)
    V.set_wanted("userA", True)
    monkeypatch.setattr("app.api.voice_ws.calls.device_on_call", lambda account: "n1")
    assert client.post("/api/agent", json={"message": "هلا"}, headers=_h()).get_json()["robot_voice"] == \
        {"spoken": False, "why": "on_call"}


def test_what_is_read_aloud_has_no_markdown_or_links():
    assert V.speakable("**هلا** [هون](https://x.y/z) شوف `كود` https://a.b") == "هلا هون شوف كود"
    assert V.speakable("هاي الطريقة:\n```python\nx = 1\n```\nوخلص") == "هاي الطريقة:\n\nوخلص"


# ── a long reply, a few sentences at a time ──

def _story(n=40):
    return " ".join(f"وكان يا ما كان في قديم الزمان ولد اسمه {i}." for i in range(n))


def _fake_speech(monkeypatch, made, before=lambda text: None):
    """Gemini's speech, faked: each piece's words are kept, and its audio is a chunk per piece."""
    import threading
    from app.integrations import gemini_tts
    lock = threading.Lock()

    def synth(text, mood="neutral", api_key=""):
        before(text)
        with lock:
            made.append(text)
        return gemini_tts._pcm_to_wav(b"\x01\x00" * 960, 24000)
    monkeypatch.setattr(gemini_tts, "synthesize_voice_with_gemini", synth)
    monkeypatch.setattr("app.features.usage_store.add_voice_seconds", lambda uid, s: None)


def test_a_long_story_is_made_a_few_sentences_at_a_time_and_said_whole(home, monkeypatch):
    import threading
    story = _story()
    first_out = threading.Event()
    waited = []

    def before(text):
        if not text.startswith("وكان يا ما كان في قديم الزمان ولد اسمه 0."):
            waited.append(first_out.wait(5))   # the rest is made while the first plays
    made, pushed = [], []
    _fake_speech(monkeypatch, made, before)
    monkeypatch.setattr(V, "push", lambda node, pcm: pushed.append(pcm) or first_out.set())
    assert len(story) > 1200 and V.say("userA", "n1", story)
    assert len(made) > 2 and all(len(t) <= V.PIECE_CHARS for t in made)
    assert len(made[0]) <= V.FIRST_CHARS and all(waited)
    assert " ".join(sorted(made, key=story.index)) == story   # every word, none cut off
    assert len(pushed) == len(made)


def test_a_piece_that_cannot_be_made_ends_her_words_there(home, monkeypatch):
    from app.integrations import gemini_tts
    story = _story()
    second = V.pieces(V.speakable(story))[1]

    def synth(text, mood="neutral", api_key=""):
        return None if text == second else gemini_tts._pcm_to_wav(b"\x01\x00" * 960, 24000)
    monkeypatch.setattr(gemini_tts, "synthesize_voice_with_gemini", synth)
    monkeypatch.setattr("app.features.usage_store.add_voice_seconds", lambda uid, s: None)
    pushed = []
    monkeypatch.setattr(V, "push", lambda node, pcm: pushed.append(pcm))
    V.say("userA", "n1", story)
    assert len(pushed) == 1   # never a story with a hole in it


def test_the_robots_socket_is_asked_for_while_her_first_words_are_made(home, monkeypatch):
    seen = []
    _fake_speech(monkeypatch, [], before=lambda text: seen.append((list(home.opened), V.pending("n1"))))
    assert V.say("userA", "n1", "هلا. كيفك؟")
    assert seen[0] == (["n1"], True)       # it opens while the speech is made, not after
    assert home.opened == ["n1"]           # and only once
    while V.take("n1"):
        pass
    assert not V.pending("n1")             # nothing more is coming: the socket may end


# ── what waits for the robot's socket ──

def test_words_ask_the_robot_once_to_open_and_old_ones_never_play_late(home, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(V.time, "monotonic", lambda: clock[0])
    V.push("n1", WORDS)
    V.push("n1", WORDS)
    assert home.opened == ["n1"] and V.pending("n1") and V.speaking("n1")
    clock[0] += V.OPEN_WAIT_S + 1
    V.push("n1", b"\x01\x00" * 960)
    assert sum(1 for _ in iter(lambda: V.take("n1"), None)) == 1   # the stale ones were dropped
    assert home.opened == ["n1", "n1"]


def test_an_open_socket_is_not_asked_for_again(home):
    with V.attached("n1"):
        V.push("n1", WORDS)
    assert home.opened == []


def test_a_socket_that_closed_under_her_words_is_asked_for_only_while_they_wait(home, monkeypatch):
    """The ask comes a little after the close: it reached the robot for words cut by then, and in the
    tests, one minutes later in another file."""
    late = []
    monkeypatch.setattr(V.threading, "Timer", lambda s, f, args: type("T", (), {
        "daemon": False, "start": lambda self: late.append(lambda: f(*args))})())
    with V.attached("n1"):
        V.push("n1", WORDS)
    late[0]()
    assert home.opened == ["n1"]            # they wait still
    V.cut("n1")
    late[0]()
    with V.attached("n1"):
        V.push("n1", WORDS)
        late[0]()                           # it opened by itself
    V._reset_for_tests()
    late[1]()
    assert home.opened == ["n1"]


# ── the socket ──

class Board:
    def __init__(self):
        self.frames = []

    def send(self, frame):
        self.frames.append(frame)

    def json(self):
        return [json.loads(f) for f in self.frames if isinstance(f, str)]

    def audio(self):
        return b"".join(f for f in self.frames if isinstance(f, bytes))


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def nap(self, s):
        self.t += s


def _speaking(board, clock, user="userA"):
    with active_user_profile_context(A):
        return RR.Speaking(board.send, user, "n1", clock=clock, nap=clock.nap).run()


def test_her_words_play_then_a_silence_then_the_socket_ends(home):
    V.push("n1", WORDS)
    board, clock = Board(), Clock()
    assert _speaking(board, clock) == "stopped"
    frames = board.json()
    assert frames[0] == {"type": "radio", "gain": 100} and frames[-1] == {"type": "radio_end", "why": "stopped"}
    audio = board.audio()
    assert audio.startswith(WORDS) and audio[len(WORDS):] == RR._TAIL
    assert clock.t >= len(audio) / radio_stream.BYTES_PER_S + RR.LINGER_S


def test_a_call_holds_the_socket_open_between_her_turns(home):
    board, clock = Board(), Clock()
    V.hold("n1", 30)
    V.push("n1", WORDS)
    orig = V.held

    def held(node_id):
        # The call lets go once she has been quiet a while.
        return orig(node_id) and clock.t < 20
    V.held = held
    try:
        assert _speaking(board, clock) == "stopped"
    finally:
        V.held = orig
    assert clock.t >= 20


def test_a_cut_drops_what_the_robot_holds(home):
    board, clock = Board(), Clock()
    V.push("n1", WORDS)
    V.cut("n1")
    assert not V.pending("n1") and not V.speaking("n1")
    assert _speaking(board, clock) == "stopped"
    assert {"type": "radio", "want": False} in board.json()
    assert board.audio() == b""


def test_a_station_that_starts_takes_the_socket_over(home, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"radio": ["userA"]}')
    R.init_radio_store(home)
    V.push("n1", WORDS)
    with active_user_profile_context(A):
        R.start({"uuid": "s0", "name": "s0", "url": "https://ok/0", "backups": []}, R.ROBOT, node_id="n1")
    assert _speaking(Board(), Clock()) == "radio"


def test_over_a_playing_station_her_words_go_in_first_at_her_own_level(home, monkeypatch):
    station = b"\x02\x00" * 960
    monkeypatch.setenv("SANDY_FLAGS", '{"radio": ["userA"]}')
    R.init_radio_store(home)
    monkeypatch.setattr(RR, "POLL_S", 0.05)
    monkeypatch.setattr(RR, "AHEAD_S", 0.2)
    monkeypatch.setattr("app.brain.stm.recent_turns_for_user", lambda uid, limit=6: [])

    class Feeder:
        def __init__(self, url):
            import queue
            self.q, self.cpu_s, self.failed, self.ended = queue.Queue(), 0.0, "", False
            for _ in range(200):
                self.q.put(station)

        def dead(self, now):
            return False

        def close(self):
            pass
    monkeypatch.setattr(RR, "_Feeder", Feeder)
    with active_user_profile_context(A):
        R.start({"uuid": "s0", "name": "s0", "url": "https://ok/0", "backups": []}, R.ROBOT, node_id="n1")
        R.change(gain=50)
    V.push("n1", b"\x10\x00" * 960)
    board, clock = Board(), Clock()
    sent = []

    def send(frame):
        board.send(frame)
        if isinstance(frame, bytes):
            sent.append(frame)
            if len(sent) == 4:
                with active_user_profile_context(A):
                    R.stop()
    with active_user_profile_context(A):
        relay = RR.Relay(send, "userA", "n1", clock=clock, wall=lambda: 0.0, nap=clock.nap)
        relay.run()
    assert sent[0] == b"\x20\x00" * 960   # her words first, twice as loud as a station at 50
    assert sent[1] == station


# ── the app's call ──

def _call_relay(monkeypatch, script, route=("n1", "")):
    """The app's call with his switch on: real `_live_to_device`, fake Gemini (test_voice_relay)."""
    import asyncio

    from test_voice_relay import _Gemini, _Ws

    from app.api.voice_ws import _config, memory
    from test_voice_relay import alone
    pushed, cuts, holds = [], [], []
    monkeypatch.setattr(V, "route", lambda uid: route)
    monkeypatch.setattr(V, "push", lambda node, data: pushed.append((node, data)))
    monkeypatch.setattr(V, "cut", lambda node: cuts.append(node))
    monkeypatch.setattr(V, "hold", lambda node, s: holds.append((node, s)))
    ws, state = _Ws(), {}
    channel = memory._channel_name.set(_config._APP_CHANNEL)
    try:
        asyncio.run(alone(ws, _Gemini(script), state))
    finally:
        memory._channel_name.reset(channel)
    return ws, state, pushed, cuts, holds


def test_on_the_apps_call_her_voice_plays_from_the_robot_not_the_phone(monkeypatch):
    from test_voice_relay import _audio, _content
    a, b = b"\x01\x00" * 100, b"\x02\x00" * 100
    ws, state, pushed, _, holds = _call_relay(monkeypatch, [_audio(a), _audio(b), _content(turn_complete=True)])
    assert ws.audio() == [] and pushed == [("n1", a), ("n1", b)]
    assert {"type": "robot_voice", "on": True} in ws.frames() and state["robot_node"] == "n1"
    assert holds[-1] == ("n1", 0), "the robot's socket was held past the call"


def test_with_no_robot_that_can_speak_the_phone_plays_her_and_the_app_is_told_why(monkeypatch):
    from test_voice_relay import _audio, _content
    a = b"\x01\x00" * 100
    ws, state, pushed, _, _ = _call_relay(monkeypatch, [_audio(a), _content(turn_complete=True)],
                                          route=(None, "offline"))
    assert ws.audio() == [a] and pushed == [] and state["robot_node"] is None
    assert {"type": "robot_voice", "on": False, "why": "offline"} in ws.frames()


def test_with_his_switch_off_nothing_changes_and_nothing_is_said(monkeypatch):
    from test_voice_relay import _audio, _content
    a = b"\x01\x00" * 100
    ws, _, pushed, _, _ = _call_relay(monkeypatch, [_audio(a), _content(turn_complete=True)], route=(None, "off"))
    assert ws.audio() == [a] and pushed == []
    assert not [f for f in ws.frames() if f["type"] == "robot_voice"]


def test_when_he_speaks_over_her_the_robot_drops_her_reply(monkeypatch):
    from test_voice_relay import _audio, _content
    a, b = b"\x01\x00" * 100, b"\x02\x00" * 100
    _, _, pushed, cuts, _ = _call_relay(monkeypatch, [_audio(a), _content(interrupted=True), _audio(b),
                                                      _content(turn_complete=True)])
    assert cuts == ["n1"] and pushed[0] == ("n1", a)


def test_while_the_robot_speaks_the_phones_microphone_is_silence(home, monkeypatch):
    from app.api.voice_ws import turn_detector
    voice = b"\x00\x10" * 320
    assert turn_detector._without_her_echo({}, voice) == voice
    assert turn_detector._without_her_echo({"robot_node": "n1"}, voice) == voice   # nothing given to it
    V.push("n1", WORDS)
    assert turn_detector._without_her_echo({"robot_node": "n1"}, voice) == bytes(len(voice))


def test_a_new_reply_takes_the_place_of_the_one_playing(home, monkeypatch):
    pushed = []
    _fake_speech(monkeypatch, [])
    monkeypatch.setattr(V, "_reply_no", {"n1": 1})

    def push(node, pcm):
        pushed.append(pcm)
        V._reply_no["n1"] = 2           # his next message is answered while this one plays
    monkeypatch.setattr(V, "push", push)
    V.say("userA", "n1", _story(), 1)
    assert len(pushed) == 1
    assert V.say("userA", "n1", "هلا. كيفك؟", 2)

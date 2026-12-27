"""The radio neither dies nor lies (December audit B4-05, B7a-01, B7a-02, B7a-05, B7a-07, B7a-09,
B7a-10, B7a-13, B7a-14, B4-18)."""
from __future__ import annotations

import http.server
import io
import threading
import time
from datetime import datetime, timedelta, timezone

import av
import pytest
from brain_fakes import A, brain_db  # noqa: F401
from pymongo.errors import AutoReconnect
from test_radio_health import _wav
from test_radio_relay import (  # noqa: F401
    Board,
    _relay,
    _run_in_thread,
    _start,
    _station,
    _wait,
    radio,
)
from test_radio_tools import _dir, _robot, _run, on  # noqa: F401

from app.api.voice_ws import radio_relay as RR
from app.brain import lang
from app.features import radio_health, radio_stream
from app.features import radio_store as R
from app.features import robot_voice as V
from app.services import schedule_runner
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture(autouse=True)
def _fresh():
    V._reset_for_tests()
    RR._phrases.clear()
    yield
    V._reset_for_tests()
    RR._phrases.clear()


def _now_of(db):
    return db[R.COLLECTION].find_one({"user_id": "userA"})["now"]


def _hours_ago(db, hours=1, **more):
    at = datetime.now(timezone.utc) - timedelta(hours=hours)
    db[R.COLLECTION].update_one({"user_id": "userA"}, {"$set": {"now.started_at": at, **more}})


# ── a database that fails ──

def test_a_failed_read_never_ends_the_radio(radio, monkeypatch):  # noqa: F811
    _start(_station())
    board, fails = Board(), []
    real = R._coll

    def coll():
        if relay.bytes_out and len(fails) < 4:
            fails.append(1)
            raise AutoReconnect("blip")
        return real()
    relay = _relay(board)
    monkeypatch.setattr(R, "_coll", coll)
    monkeypatch.setattr(RR, "QUIET_EVERY_S", 0.06)
    t, out = _run_in_thread(relay)
    assert _wait(lambda: len(fails) == 4)
    time.sleep(0.3)
    assert t.is_alive() and not out
    with active_user_profile_context(A):
        R.stop()
    t.join(5)
    assert out["why"] == "stopped"


def test_a_row_that_cannot_be_read_at_the_start_is_tried_again_not_nothing(radio, monkeypatch):  # noqa: F811
    _start(_station())

    def down():
        raise AutoReconnect("down")
    monkeypatch.setattr(R, "_coll", down)
    board = Board()
    with active_user_profile_context(A):
        assert _relay(board).run() == "restart"
    assert board.json() == [{"type": "radio_end", "why": "restart"}]


# ── a radio its robot dropped ──

def test_a_radio_its_robot_dropped_is_stopped_on_the_row_too(on):  # noqa: F811
    _robot(on)
    _run("radio_play", mood="news", where="robot")
    schedule_runner._sweep_jobs(None)
    assert _now_of(on)["state"] == R.PLAYING                     # just asked for
    _hours_ago(on, **{"now.relay_at": datetime.now(timezone.utc)})
    schedule_runner._sweep_jobs(None)
    assert _now_of(on)["state"] == R.PLAYING                     # its stream runs
    _hours_ago(on, **{"now.relay_at": datetime.now(timezone.utc) - timedelta(seconds=R.GONE_S + 5)})
    schedule_runner._sweep_jobs(None)
    assert _now_of(on)["state"] == R.STOPPED


def test_a_robot_on_a_call_keeps_its_radio_for_after_it(on, monkeypatch):  # noqa: F811
    from app.api.voice_ws import calls
    _robot(on)
    _run("radio_play", mood="news", where="robot")
    _hours_ago(on)
    monkeypatch.setattr(calls, "device_on_call", lambda account: "n1")
    assert R.sweep() == 0 and _now_of(on)["state"] == R.PLAYING
    monkeypatch.setattr(calls, "device_on_call", lambda account: "")
    assert R.sweep() == 0                                        # a moment to open it again


def test_the_phones_radio_is_not_the_sweeps(on):  # noqa: F811
    _run("radio_play", mood="news")
    _hours_ago(on)
    assert R.sweep() == 0 and _now_of(on)["state"] == R.PLAYING


def test_the_stream_says_it_runs(radio, monkeypatch):  # noqa: F811
    monkeypatch.setattr(R, "BEAT_S", 0.1)
    _start(_station())
    t, _ = _run_in_thread(_relay(Board()))
    assert _wait(lambda: _now_of(radio).get("relay_at"))
    first = _now_of(radio)["relay_at"]
    assert _wait(lambda: _now_of(radio)["relay_at"] > first)
    with active_user_profile_context(A):
        R.stop()
    t.join(5)


def test_asked_again_for_a_radio_that_dropped_it_is_opened_again(on):  # noqa: F811
    _robot(on)
    _run("radio_play", mood="news", where="robot")
    _hours_ago(on)
    again = _run("radio_play", mood="news", where="robot")
    assert again["ok"] and on.robot_opens == ["n1", "n1"]
    _hours_ago(on)
    with V.attached("n1"):
        _run("radio_play", mood="news", where="robot")
    assert on.robot_opens == ["n1", "n1"]


# ── what he set stays ──

def test_the_sleep_timer_outlives_the_next_station(on):  # noqa: F811
    _run("radio_play", mood="sleep")
    asked = _run("radio_control", action="sleep", minutes=30)["radio"]["stop_at"]
    assert _run("radio_control", action="next")["radio"]["stop_at"] == asked
    _run("radio_control", action="stop")
    assert _run("radio_play", mood="sleep")["radio"]["stop_at"] is None


def test_an_old_timer_is_not_taken_up(on):  # noqa: F811
    _run("radio_play", mood="sleep")
    with active_user_profile_context(A):
        R.change(stop_at=datetime.now(timezone.utc) - timedelta(minutes=5))
    assert _run("radio_play", mood="news")["radio"]["stop_at"] is None


def test_his_station_wins_over_the_one_that_replaces_a_dead_one(radio, monkeypatch):  # noqa: F811
    his = _station(uuid="his", url="https://ok/his")
    monkeypatch.setattr(RR, "POLL_S", 60.0)

    def moods(mood, language):
        with active_user_profile_context(A):
            if R.playing()["station"]["uuid"] != "his":
                R.change(station=his)       # he picks as the dead one is noticed
        return [_station(uuid="other", url="https://ok/other")]
    monkeypatch.setattr(R, "mood_stations", moods)
    _start(_station(uuid="gone", url="https://dead/0"))
    board = Board()
    relay = _relay(board)
    t, _ = _run_in_thread(relay)
    assert _wait(lambda: relay.station.get("uuid") == "his")
    assert board.said == [] and _now_of(radio)["station"]["uuid"] == "his"
    relay.is_open = lambda: False
    t.join(5)


# ── names ──

@pytest.mark.parametrize("said", ["راديو", "radio", "إذاعة", "أي محطة راديو", "عربي", "music station"])
def test_a_word_that_names_no_station_asks_which(on, monkeypatch, said):  # noqa: F811
    asked = _dir(monkeypatch, [])
    out = _run("radio_play", name=said)
    assert R.find_name(said) is None
    if R.names_nothing(said):
        with lang.using("ar"):
            assert not out["ok"] and out["reply"] == lang.say("radio_what") and asked == []


@pytest.mark.parametrize("said, name", [
    ("صباح", "Sabah Radio"), ("Sabah", "Sabah Radio"), ("راديو هلا", "Radio Hala"), ("هلا", "Radio Hala"),
    ("إذاعة القرآن الكريم", "Holy Quran Radio Cairo"), ("بي بي سي", "BBC Arabic"),
    ("شغلي راية", "Raya FM"), ("monte carlo", "Monte Carlo Doualiya"), ("groove salad", "SomaFM Groove Salad"),
    ("صوت الغد", "Sawt El Ghad"), ("راديو طرب", "Tarab Radio"), ("أم كلثوم", "Om Kalthoum")])
def test_real_names_are_still_found(said, name):
    assert (R.find_name(said) or {}).get("name_en") == name


def test_part_of_a_word_is_not_a_name():
    assert R.find_name("الهلال") is None and R.find_name("راي") is None


# ── the stream ──

def _mp3(seconds: float, kbit: int) -> bytes:
    out = io.BytesIO()
    with av.open(out, "w", format="mp3") as box, av.open(_wav(seconds)) as sound:
        track = box.add_stream("mp3", rate=44100)
        track.bit_rate = kbit * 1000
        for frame in sound.decode(audio=0):
            box.mux(track.encode(frame))
        box.mux(track.encode(None))
    return out.getvalue()


@pytest.fixture
def slow_station():
    """A live station at 64 kbit, sent as it is played; past its sound, a byte now and then."""
    sound = _mp3(4.0, 64)

    class Slow(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.end_headers()
            try:
                for at in range(0, len(sound), 800):
                    self.wfile.write(sound[at:at + 800])
                    self.wfile.flush()
                    time.sleep(0.1)
                while not over.is_set():
                    self.wfile.write(b"\0")
                    self.wfile.flush()
                    time.sleep(0.1)
            except OSError:
                pass

        def log_message(self, *a):
            pass
    over = threading.Event()
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Slow)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/live"
    over.set()
    server.shutdown()


def test_a_slow_station_is_heard_as_it_comes_and_a_trickle_ends_in_time(slow_station, monkeypatch):
    monkeypatch.setattr(radio_stream, "_checked", lambda url: (url, ["127.0.0.1"]))
    got = radio_stream.probe(slow_station, 0.2, 3.0)
    assert got["ok"] and got["ms_first_audio"] < 2500, got
    began = time.monotonic()
    assert radio_stream.probe(slow_station, 60.0, 5.0) == {"ok": False, "error": "dead"}
    assert time.monotonic() - began < 7


# ── her sentence, and the phone's word ──

def test_a_sentence_that_could_not_be_made_is_tried_again(monkeypatch):
    made = [None, _wav(0.2).getvalue()]
    monkeypatch.setattr("app.integrations.gemini_tts.synthesize_voice_with_gemini", lambda t: made.pop(0))
    clock = [1000.0]
    monkeypatch.setattr(RR.time, "monotonic", lambda: clock[0])
    assert RR._phrase("radio_switched", "ar") == []
    assert RR._phrase("radio_switched", "ar") == [] and len(made) == 1      # not at every station
    clock[0] += RR._PHRASE_AGAIN_S + 1
    assert RR._phrase("radio_switched", "ar") and not made
    assert RR._phrase("radio_switched", "ar")


def test_a_uuid_the_app_makes_up_makes_no_row(on):  # noqa: F811
    radio_health.note_phone_dead("made-up")
    assert on[R.HEALTH].count_documents({}) == 0

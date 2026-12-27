"""The radio's tools and store (phase six, `brain/tools_radio`, `features/radio_store`): a mood
plays from the curated file, a name finds its alias first, a country or a genre asks the
directory; one station per account; the same ask twice opens one stream; the robot only when it
can; nothing from YouTube or a paid service anywhere. In both languages."""
from __future__ import annotations

import json
import pathlib
from datetime import datetime, timezone

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401

from app.blocks import events
from app.brain import lang, tools, tools_radio
from app.brain.ctx import TurnCtx
from app.features import radio_store as R
from app.features import radio_stream
from app.utils.user_profiles import active_user_profile_context

ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"radio": ["userA", "userB"]}')
    R.init_radio_store(brain_db)
    monkeypatch.setattr(R, "count_play", lambda uuid: None)
    sent = []
    monkeypatch.setattr(R, "open_on_robot", lambda node_id: sent.append(node_id) or True)
    monkeypatch.setattr(radio_stream, "probe", lambda url, *a, **k: {"ok": True, "url_now": url,
                                                                    "ms_first_audio": 10})
    brain_db.robot_opens = sent
    return brain_db


def _run(tool, /, profile=A, language="ar", source="chat", **args):
    with active_user_profile_context(profile), lang.using(language), events.using_source(source):
        return tools.execute(tool, args, TurnCtx(user_id=profile["chat_id"], turn_id="t1"))


def _robot(db, user="userA", **over):
    node = {"node_id": "n1", "user_id": user, "capabilities": ["radio"], "firmware_version": "0.13.0",
            "online": True, "last_seen": datetime.now(timezone.utc), **over}
    db["sandy_nodes"].insert_one(node)


def _dir(monkeypatch, rows):
    asked = []
    monkeypatch.setattr(R, "search", lambda **q: asked.append(q) or [dict(r) for r in rows])
    return asked


# ── the curated file ──

def test_the_curated_file_has_thirty_five_stations_each_with_a_backup():
    moods = json.loads((ROOT / "cloud/app/data/radio_stations.json").read_text())["moods"]
    assert tuple(moods) == R.MOODS
    seen = set()
    for mood, stations in moods.items():
        assert len(stations) == R.PER_MOOD, mood
        primaries = {s["uuid"] for s in stations}
        for s in stations:
            assert s["backup_uuid"] and s["backup_uuid"] not in primaries and s["backup_url"] != s["url"]
            for url in (s["url"], s["backup_url"]):
                assert url.startswith("https://") and not url.lower().endswith(".m3u8") and R.allowed_url(url)
            assert s["name_ar"] and s["name_en"] and s["backup_name_ar"] and s["backup_name_en"]
            seen |= {s["uuid"], s["backup_uuid"]}
    assert len(seen) == 70, "every station and every backup is its own"


def test_no_youtube_or_paid_source_anywhere():
    files = [*ROOT.glob("cloud/**/*.py"), *ROOT.glob("cloud/**/*.json"), *ROOT.glob("ios/**/*.swift")]
    for path in files:
        if path.name == "radio_store.py":
            continue   # the block list itself
        text = path.read_text(encoding="utf-8", errors="ignore").lower()
        assert not [b for b in R.BLOCKED_HOSTS if b in text], path
    for url in ("https://www.youtube.com/watch?v=x", "https://youtu.be/x", "https://r1.googlevideo.com/a",
                "https://open.spotify.com/x", "https://www.anghami.com/x", "https://soundcloud.com/x",
                "https://music.apple.com/x", "https://tidal.com/x", "https://music.amazon.com/x",
                "https://www.deezer.com/x"):
        assert not R.allowed_url(url), url
    assert R._station({"stationuuid": "u", "name": "x", "url_resolved": "https://www.youtube.com/live",
                       "codec": "MP3"}) is None


# ── playing ──

@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_mood_plays_a_curated_station(on, language):
    out = _run("radio_play", language=language, mood="arabic_calm")
    first = R.curated()["arabic_calm"][0]
    with lang.using(language):
        assert out["ok"] and out["reply"] == lang.say("radio_playing", name=R.name_of(first, language))
    assert out["radio"]["station"]["url"] == first["url"] and out["radio"]["where"] == "phone"
    assert out["radio"]["station"]["backups"] == [first["backup_url"]]


@pytest.mark.parametrize("language,said", [("ar", "ام كلثوم"), ("en", "Om Kalthoum")])
def test_a_name_finds_the_curated_alias_first(on, monkeypatch, language, said):
    asked = _dir(monkeypatch, [])
    out = _run("radio_play", language=language, name=said)
    assert out["ok"] and out["radio"]["station"]["uuid"].startswith("d792c407") and not asked


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_country_and_a_genre_ask_the_directory(on, monkeypatch, language):
    asked = _dir(monkeypatch, [{"uuid": "d1", "name": "Radio One", "url": "https://one.example/live"}])
    assert _run("radio_play", language=language, country="ps")["ok"]
    assert _run("radio_play", language=language, genre="Jazz")["ok"]
    assert asked[0]["country"] == "PS" and asked[1]["genre"] == "jazz"


# Owner's decision, 9 Dec 2026: the phone plays http stations too (its media-only transport
# exception); the robot stays on https.
def test_the_phone_plays_http_from_the_directory_and_the_robot_only_https(on, monkeypatch):
    _dir(monkeypatch, [{"uuid": "d1", "name": "Plain", "url": "http://plain.example/live"}])
    out = _run("radio_play", genre="jazz")
    assert out["ok"] and out["radio"]["station"]["url"] == "http://plain.example/live"
    _robot(on)
    out = _run("radio_play", genre="jazz", where="robot")
    with lang.using("ar"):
        assert not out["ok"] and out["reply"] == lang.say("radio_none_found", what="jazz")


def test_the_phone_only_stations_are_http_and_found_by_name():
    stations = R.phone_only()
    assert [s["name_en"] for s in stations] == ["Monte Carlo Doualiya"]
    moods = [s for mood in R.MOODS for s in R.curated()[mood]]
    for s in stations:
        assert s["url"].startswith("http://") and R.allowed_url(s["url"]) and s not in moods
        assert s["backup_url"].startswith("https://") and R.allowed_url(s["backup_url"])
        assert not s["url"].lower().endswith(".m3u8")
    assert R.find_name("مونت كارلو")["name_en"] == "Monte Carlo Doualiya"


@pytest.mark.parametrize("language,said", [("ar", "مونت كارلو"), ("en", "Monte Carlo")])
def test_a_phone_only_station_plays_its_http_link_on_the_phone_and_only_https_on_the_robot(
        on, monkeypatch, language, said):
    asked = _dir(monkeypatch, [])
    [mcd] = R.phone_only()
    phone = _run("radio_play", language=language, name=said)
    assert phone["ok"] and phone["radio"]["station"]["url"] == mcd["url"] and not asked
    _robot(on)
    robot = _run("radio_play", language=language, name=said, where="robot")
    assert robot["ok"] and robot["radio"]["station"]["url"] == mcd["backup_url"]
    assert robot["radio"]["station"]["backups"] == []


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_robot_never_gets_an_http_link_even_as_his_favourite(on, language):
    with active_user_profile_context(A):
        R.save_favorite({"uuid": "p1", "name": "Plain", "url": "http://plain.example/live",
                         "backups": ["http://plain.example/b"]})
    _robot(on)
    _run("radio_play", language=language, mood="news", where="robot")
    out = _run("radio_control", language=language, action="favorite_play")
    with lang.using(language):
        assert not out["ok"] and out["reply"] == lang.say("radio_robot_phone_only", name="Plain")
    assert on.robot_opens == ["n1"]


def test_the_first_directory_station_that_answers_plays(on, monkeypatch):
    _dir(monkeypatch, [{"uuid": f"d{i}", "name": f"S{i}", "url": f"https://s{i}.example/"} for i in range(5)])
    monkeypatch.setattr(radio_stream, "probe", lambda url, *a, **k: {"ok": "s2" in url, "url_now": url})
    out = _run("radio_play", genre="jazz")
    assert out["radio"]["station"]["uuid"] == "d2"


def test_a_directory_that_is_down_says_so(on, monkeypatch):
    def down(**q):
        raise R.DirectoryDown()
    monkeypatch.setattr(R, "search", down)
    out = _run("radio_play", country="LB")
    with lang.using("ar"):
        assert not out["ok"] and out["reply"] == lang.say("radio_directory_down")


def test_a_benched_station_plays_its_backup(on):
    first = R.curated()["news"][0]
    on[R.HEALTH].insert_one({"_id": first["uuid"], "benched": True})
    out = _run("radio_play", language="en", mood="news")
    assert out["radio"]["station"]["uuid"] == first["backup_uuid"]
    assert out["radio"]["station"]["name"] == first["backup_name_en"]


def test_one_station_per_user_a_new_one_stops_the_other(on):
    _run("radio_play", mood="news")
    _run("radio_play", mood="quran")
    rows = list(on[R.COLLECTION].find({"user_id": "userA"}))
    assert len(rows) == 1 and rows[0]["now"]["station"]["mood"] == "quran"


def test_the_same_ask_twice_opens_one_stream(on):
    _robot(on)
    first = _run("radio_play", mood="news", where="robot")
    again = _run("radio_play", mood="news", where="robot")
    assert first["ok"] and again["ok"] and on.robot_opens == ["n1"]
    assert first["radio"]["rev"] == again["radio"]["rev"]
    with lang.using("ar"):
        assert again["reply"] == lang.say("radio_already", name=first["radio"]["station"]["name"])


def test_a_user_cannot_read_or_stop_anothers_radio(on):
    _run("radio_play", mood="news")
    out = _run("radio_control", profile=B, action="stop")
    assert not out["ok"]
    with active_user_profile_context(A):
        assert R.playing()["state"] == R.PLAYING
    with active_user_profile_context(B):
        assert R.row() == {}


# ── the robot ──

@pytest.mark.parametrize("language", ["ar", "en"])
@pytest.mark.parametrize("node,why", [(None, "none"), ({"firmware_version": "0.12.1"}, "old"),
                                      ({"capabilities": []}, "old"), ({"online": False}, "offline")])
def test_old_firmware_or_offline_robot_offers_the_phone(on, language, node, why):
    if node is not None:
        _robot(on, **node)
    out = _run("radio_play", language=language, mood="news", where="robot")
    with lang.using(language):
        assert not out["ok"] and out["reply"] == lang.say(f"radio_robot_{why}")
    assert not on.robot_opens


def test_the_robot_is_told_to_open_from_the_app_not_from_its_own_call(on):
    _robot(on)
    _run("radio_play", mood="news", where="robot")
    assert on.robot_opens == ["n1"]
    _run("radio_play", mood="quran", source="robot")
    assert on.robot_opens == ["n1"], "its own call opens the radio itself once the call ends"
    with active_user_profile_context(A):
        assert R.playing()["where"] == "robot" and R.playing()["node_id"] == "n1"


# ── control ──

def test_louder_quieter_and_their_bounds(on):
    _run("radio_play", mood="focus")
    assert _run("radio_control", action="louder")["radio"]["gain"] == 65
    assert _run("radio_control", action="quieter")["radio"]["gain"] == 50
    assert _run("radio_control", action="volume", value=500)["radio"]["gain"] == 100
    assert _run("radio_control", action="volume", value=1)["radio"]["gain"] == 10


def test_next_never_repeats_the_last_five(on):
    _run("radio_play", mood="sleep")
    seen = []
    for _ in range(4):
        out = _run("radio_control", action="next")
        seen.append(out["radio"]["station"]["uuid"])
    assert len(set(seen)) == 4


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_sleep_timer_and_its_cancel(on, language):
    _run("radio_play", mood="sleep")
    out = _run("radio_control", language=language, action="sleep", minutes=30)
    stop_at = datetime.fromisoformat(out["radio"]["stop_at"])
    assert 29 * 60 < (stop_at - datetime.now(timezone.utc)).total_seconds() <= 30 * 60
    assert not _run("radio_control", action="sleep", minutes=0)["ok"]
    assert _run("radio_control", action="sleep_cancel")["radio"]["stop_at"] is None


def test_the_favourite_is_saved_and_played(on):
    _run("radio_play", mood="tarab")
    name = _run("radio_control", action="now")["reply"]
    assert _run("radio_control", action="favorite_save")["ok"]
    _run("radio_control", action="stop")
    out = _run("radio_control", action="favorite_play")
    assert out["ok"] and out["radio"]["station"]["name"] in name


def test_stop_and_nothing_playing(on):
    assert not _run("radio_control", action="stop")["ok"]
    _run("radio_play", mood="news")
    assert _run("radio_control", action="stop")["radio"]["action"] == "stop"
    with active_user_profile_context(A):
        assert R.playing() is None


# ── the switch ──

def test_radio_switch_off_hides_the_tools_routes_and_socket(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    names = {t["function"]["name"] for t in tools.openai_tools("userA")}
    assert not names & set(tools_radio.NAMES)
    assert not {d["name"] for d in tools.declarations("userA")} & set(tools_radio.NAMES)
    assert not _run("radio_play", mood="news")["ok"]
    from app.brain import context, prompt_rules
    assert prompt_rules.RADIO_RULE not in context.build_system("userA", "hi")
    monkeypatch.setenv("SANDY_FLAGS", '{"radio": ["userA"]}')
    assert set(tools_radio.NAMES) <= {t["function"]["name"] for t in tools.openai_tools("userA")}


def test_the_radio_change_rides_on_the_turn_for_the_app(on):
    with active_user_profile_context(A), lang.using("ar"):
        ctx = TurnCtx(user_id="userA")
        tools.execute("radio_play", {"mood": "news"}, ctx)
    assert ctx.artifacts["radio"]["action"] == "play" and ctx.artifacts["radio"]["station"]["url"]


def test_the_radio_goes_to_another_place_with_the_station_that_plays(on):
    _robot(on)
    first = _run("radio_play", mood="news", where="robot")
    moved = _run("radio_play", where="phone")
    assert moved["ok"] and moved["radio"]["where"] == "phone"
    assert moved["radio"]["station"]["uuid"] == first["radio"]["station"]["uuid"]

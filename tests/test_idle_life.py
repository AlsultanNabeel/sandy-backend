"""Her face between tasks: the server picks a small move now and then (16 Dec 2026).

With nothing running, her face only blinked, looked around and dozed, the same few seconds over
and over. The minute runner now picks one beat every few minutes for each of his online robots
that draw it (`idle_life`), on their `idle` channel: never the same move twice close together,
weighted by the time of day, with more moves unlocking the longer he has had her. Nothing in his
quiet hours, in Focus, on a call or while her busy pill shows work; with only the radio on her
she hums along.
"""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from brain_fakes import A, brain_db  # noqa: F401 (fixture)
from robot_fakes import says

from app.integrations.robot_link import Sent
from app.features import idle_life, idle_glances, idle_moves, notify_prefs, radio_store
from app.integrations import robot_link
from app.utils.user_profiles import active_user_profile_context

MINE, OLD, THEIRS = "8421", "8422", "9001"
FACE = [{"id": "screen", "kind": "pwm"}]
# 10:00 in Cairo, a Wednesday.
NOON = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)
STATION = {"uuid": "s1", "name": "Monte Carlo", "name_ar": "مونت كارلو", "name_en": "Monte Carlo",
           "url": "https://example.org/live"}


def beat(node: str, caps=("idle_life", "screen_busy")) -> None:
    body = {"online": True, "uptime": 100, "outputs": FACE, "capabilities": list(caps)}
    says(node, body)


@pytest.fixture
def sent(brain_db, monkeypatch):  # noqa: F811
    out = []
    monkeypatch.setattr(robot_link.RobotLinks, "_command",
                        lambda self, address, payload: out.append((address, payload)) or Sent(True))
    monkeypatch.setenv("SANDY_FLAGS", '{"idle_life": ["userA"]}')
    paired = NOON - timedelta(days=30)
    for node, uid, caps in ((MINE, "userA", ("idle_life",)), (OLD, "userA", ()),
                            (THEIRS, "userB", ("idle_life",))):
        brain_db["sandy_nodes"].insert_one({"node_id": node, "user_id": uid, "label": "ساندي",
                                            "outputs": [], "telemetry": {}, "paired_at": paired})
        beat(node, caps)
    out.clear()
    return out


def beats(sent, node=MINE):
    return [json.loads(p) for t, p in sent if t == f"{node}/idle"]


def run(brain_db, minutes: int, start=NOON, seed: int = 7):  # noqa: F811
    rng = random.Random(seed)
    for m in range(minutes):
        idle_life.tick(brain_db, now=start + timedelta(minutes=m), rng=rng)


def test_a_beat_goes_only_to_his_online_robots_that_draw_it(sent, brain_db):  # noqa: F811
    idle_life.tick(brain_db, now=NOON, rng=random.Random(1))
    assert len(beats(sent)) == 1
    assert beats(sent, OLD) == [] and beats(sent, THEIRS) == []   # no capability; switch off
    got = beats(sent)[0]
    assert set(got) == {"move", "line", "ms"} and got["ms"] > 0


def test_the_switch_off_sends_nothing(sent, brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"idle_life": []}')   # on by default: off only when set
    run(brain_db, 30)
    assert beats(sent) == []


def test_beats_come_minutes_apart_never_the_same_move_close_together(sent, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        idle_life.configure(pace="normal")   # the default is a beat every minute (`always`)
    run(brain_db, 8 * 60)
    moves = [b["move"] for b in beats(sent)]
    assert 120 <= len(moves) <= 330           # one every minute and a half to three
    assert "peek" in moves                    # glances come in between
    moves = [m for m in moves if m not in ("peek", "bounce")]
    for i in range(len(moves)):
        assert moves[i] not in moves[max(0, i - idle_life.RECENT_KEEP):i]
    assert len(set(moves)) >= 15              # a month in, she has most of her moves


def test_she_has_many_moves_and_a_good_few_from_the_first_day():
    assert len(idle_moves.QUIRKS) >= 20
    assert len(idle_moves.unlocked(0)) >= 8
    assert len(idle_moves.unlocked(30)) == len(idle_moves.QUIRKS)


def test_moves_unlock_with_the_days_and_the_first_showing_says_so(sent, brain_db):  # noqa: F811
    brain_db["sandy_nodes"].update_many({}, {"$set": {"paired_at": NOON - timedelta(hours=2)}})
    run(brain_db, 6 * 60)
    first_day = [b for b in beats(sent) if b["move"] not in ("peek", "bounce")]
    assert {b["move"] for b in first_day} <= set(idle_moves.unlocked(0))
    assert all(b["line"] == "" for b in first_day)
    sent.clear()
    # Five days later the moves unlocked since (the sneeze, the fly...) are hers: each once with a line.
    run(brain_db, 6 * 60, start=NOON + timedelta(days=5))
    told = [b for b in beats(sent) if b["line"] and b["move"] not in ("peek", "bounce")]
    assert sorted(b["move"] for b in told) == sorted(set(idle_moves.unlocked(5)) - set(idle_moves.unlocked(0)))
    assert all(b["line"] == "تعلّمت حركة جديدة!" for b in told)


def test_moves_she_already_had_when_the_switch_came_on_are_not_news(sent, brain_db):  # noqa: F811
    run(brain_db, 6 * 60)
    assert all(b["line"] == "" for b in beats(sent) if b["move"] not in ("peek", "bounce"))


def test_the_time_of_day_weighs_the_move():
    morning = datetime(2026, 12, 16, 8, 0)
    evening = datetime(2026, 12, 16, 21, 0)
    assert idle_moves.part_of_day(morning) == 0 and idle_moves.part_of_day(evening) == 2
    rng = random.Random(3)
    state = {"learned": idle_moves.unlocked(30)}
    picks = [idle_life.choose(state, datetime(2026, 12, 16, 14, 0), 30, rng)["move"] for _ in range(400)]
    # The afternoon favours the fly over stretching.
    assert picks.count("fly") > 2 * picks.count("stretch")


def test_nothing_in_his_quiet_hours(sent, brain_db):  # noqa: F811
    from app.features import users_store
    users_store.collection().insert_one({"_id": "userA"})
    with active_user_profile_context(A):
        notify_prefs.save("userA", {"quiet_start": "09:00", "quiet_end": "12:00"})
    run(brain_db, 60)
    assert beats(sent) == []


def test_nothing_in_focus_or_on_a_call(sent, brain_db, monkeypatch):  # noqa: F811
    from app.api.voice_ws import calls
    from app.features import focus_store
    monkeypatch.setattr(focus_store, "active_focus", lambda: {"state": "active"})
    run(brain_db, 30)
    assert beats(sent) == []
    monkeypatch.setattr(focus_store, "active_focus", lambda: None)
    monkeypatch.setattr(calls, "live", lambda account: True)
    run(brain_db, 30, start=NOON + timedelta(hours=1))
    assert beats(sent) == []


def test_work_in_her_pill_holds_beats_and_the_radio_alone_gets_a_hum(sent, brain_db, monkeypatch):  # noqa: F811
    from app.features import robot_busy
    monkeypatch.setattr(robot_busy, "lines_for", lambda nid: ["بشتغل على: أسعار"])
    run(brain_db, 30)
    assert beats(sent) == []
    monkeypatch.undo()
    monkeypatch.setattr(robot_link.RobotLinks, "_command",
                        lambda self, address, payload: sent.append((address, payload)) or Sent(True))
    monkeypatch.setenv("SANDY_FLAGS", '{"idle_life": ["userA"]}')
    with active_user_profile_context(A):
        radio_store.start(STATION, "robot", node_id=MINE)
    sent.clear()
    run(brain_db, 30, start=NOON + timedelta(hours=1))
    assert beats(sent) and all(b == {"move": "hum", "line": "", "ms": idle_life.RADIO_HUM_MS}
                               for b in beats(sent))


def test_she_hums_as_soon_as_the_radio_starts_all_through_it_and_stops_with_it(sent, brain_db, monkeypatch):  # noqa: F811
    """16 Dec 2026: he put Fairuz on her and she never hummed. A hum came only when a beat was
    due, five seconds once every 4 to 11 minutes. Now she starts the moment the station does,
    hums on through it, and is still when it stops."""
    monkeypatch.setattr("app.utils.thread_pool.submit_background",
                        lambda fn, *a, _label=None, **k: fn(*a, **k))
    idle_life.tick(brain_db, now=NOON, rng=random.Random(1))   # her first beat: the radio is off
    sent.clear()
    with active_user_profile_context(A):
        radio_store.start(STATION, "robot", node_id=MINE)
    assert beats(sent) == [{"move": "hum", "line": "", "ms": idle_life.RADIO_HUM_MS}]
    sent.clear()
    run(brain_db, 10, start=NOON + timedelta(minutes=1))
    hums = beats(sent)
    assert len(hums) >= 8 and all(b["move"] == "hum" for b in hums)
    assert idle_life.RADIO_HUM_MS > idle_life.RADIO_HUM_GAP_S * 1000   # no gap between hums
    sent.clear()
    with active_user_profile_context(A):
        radio_store.stop()
    assert beats(sent) == [{"move": "still", "line": "", "ms": idle_life.SHOW_MS}]


def test_a_station_on_his_phone_is_no_hum(sent, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        radio_store.start(STATION, "phone")
    assert beats(sent) == []


def test_the_idle_channel_is_a_service_channel():
    assert "idle" in robot_link.SERVICE_CHANNELS


def glance(state, kind_first, local, monkeypatch, user="userA"):
    """The glance she would pick with ``kind_first`` tried first."""
    monkeypatch.setattr(random.Random, "shuffle",
                        lambda self, xs: xs.sort(key=lambda k: k != kind_first))
    return idle_glances.glance(state, user, local, random.Random(0))


CAIRO_10AM = NOON.astimezone(ZoneInfo("Africa/Cairo"))


def test_a_glance_tells_the_time_and_the_date(brain_db, monkeypatch):  # noqa: F811
    with active_user_profile_context(A):
        assert glance({}, "clock", CAIRO_10AM, monkeypatch)["line"] == "الساعة ١٠ الصبح"
        got = glance({}, "date", CAIRO_10AM, monkeypatch)
    assert got == {"key": "peek", "move": "peek", "line": "الأربعاء ١٦ كانون الأول", "glance": "date"}


def test_a_glance_never_repeats_its_kind_twice_in_a_row(brain_db, monkeypatch):  # noqa: F811
    with active_user_profile_context(A):
        assert glance({"glance": "clock"}, "clock", CAIRO_10AM, monkeypatch)["glance"] != "clock"


def test_a_glance_says_the_next_reminder_within_twelve_hours(brain_db, monkeypatch):  # noqa: F811
    from app.blocks import schedules
    with active_user_profile_context(A):
        assert glance({}, "next", CAIRO_10AM, monkeypatch)["glance"] != "next"   # none yet
        schedules.add("reminder", "اتصل بأمي", NOON + timedelta(hours=8, minutes=30))
        assert glance({}, "next", CAIRO_10AM, monkeypatch)["line"] == "٦:٣٠ المسا: اتصل بأمي"


def test_the_weather_glance_reads_only_what_was_fetched(brain_db, monkeypatch):  # noqa: F811
    from app.features import weather
    fetched = []
    monkeypatch.setattr(weather, "home_city", lambda uid: "Cairo")
    monkeypatch.setattr(weather, "cached", lambda city: None)
    monkeypatch.setattr("app.utils.thread_pool.submit_background",
                        lambda fn, *a, **k: fetched.append(a))
    with active_user_profile_context(A):
        assert glance({}, "weather", CAIRO_10AM, monkeypatch)["glance"] != "weather"
        assert fetched == [("Cairo",)]     # fetched off the minute runner, for the next glance
        monkeypatch.setattr(weather, "cached", lambda city: {"temp_c": "21", "city": "Cairo"})
        assert glance({}, "weather", CAIRO_10AM, monkeypatch)["line"] == "٢١ درجة برّا"


def coming_home(brain_db, **args):  # noqa: F811
    from app.brain import tools
    from app.brain.ctx import TurnCtx
    with active_user_profile_context(A):
        return tools.execute("coming_home", args, TurnCtx(user_id="userA"))


def test_coming_home_is_a_tool_only_with_the_switch(sent, brain_db, monkeypatch):  # noqa: F811
    from app.brain import tools
    names = {t["function"]["name"] for t in tools.openai_tools("userA")}
    assert "coming_home" in names
    monkeypatch.setenv("SANDY_FLAGS", '{"idle_life": []}')   # on by default: off only when set
    assert "coming_home" not in {t["function"]["name"] for t in tools.openai_tools("userA")}
    assert coming_home(brain_db, state="on_way")["ok"] is False


def test_on_his_way_home_she_looks_at_the_door_and_the_chat_knows(sent, brain_db, monkeypatch):  # noqa: F811
    from app.brain import context_state
    real = datetime.now(timezone.utc)
    got = coming_home(brain_db, state="on_way", minutes=30)
    assert got == {"ok": True, "state": "on_way", "reply": "تمام، رح أستناك."}
    with active_user_profile_context(A):
        assert "جاي عالبيت هلأ، قال بيوصل حوالي" in context_state.state_block()
    run(brain_db, 30, start=real)
    waits = beats(sent)
    assert len(waits) >= 7 and all(b["move"] == "look_door" for b in waits)   # every 2 to 4 minutes
    assert all(b["line"] in {"ناطرتك!", "قرّبت توصل؟", "البيت ناطرك"} for b in waits)
    assert all(waits[i]["line"] != waits[i + 1]["line"] for i in range(len(waits) - 1))


def test_a_call_on_the_robot_welcomes_him_and_ends_the_wait(sent, brain_db):  # noqa: F811
    from app.brain import context_state
    coming_home(brain_db, state="on_way")
    idle_life.heard_on_robot("userA")
    welcome = beats(sent)
    assert len(welcome) == 1 and welcome[0]["move"] == "welcome" and welcome[0]["line"]
    with active_user_profile_context(A):
        assert "جاي عالبيت" not in context_state.state_block()
    idle_life.heard_on_robot("userA")      # not waiting any more: no second welcome
    assert len(beats(sent)) == 1


def test_he_says_he_is_home_or_not_coming(sent, brain_db):  # noqa: F811
    assert coming_home(brain_db, state="arrived")["welcomed"] is False    # she was not waiting
    coming_home(brain_db, state="on_way", minutes=10)
    assert coming_home(brain_db, state="arrived")["welcomed"] is True
    coming_home(brain_db, state="on_way", minutes=10)
    coming_home(brain_db, state="cancel")
    assert coming_home(brain_db, state="arrived")["welcomed"] is False
    assert coming_home(brain_db, state="on_way", minutes=0)["ok"] is False


def test_she_stops_waiting_well_after_the_time_he_gave(sent, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        idle_life.coming(20, now=NOON)
    run(brain_db, 20, start=NOON + timedelta(minutes=115))
    assert beats(sent) and all(b["move"] != "look_door" for b in beats(sent))


def test_hours_without_a_word_she_asks_a_small_question_now_and_then(sent, brain_db):  # noqa: F811
    from app.brain import stm
    run(brain_db, 1)                                 # her first beat: his last word counts from here
    sent.clear()
    run(brain_db, 58, start=NOON + timedelta(minutes=1))
    assert beats(sent) and all(b["move"] != "bounce" for b in beats(sent))
    sent.clear()
    run(brain_db, 3 * 60, start=NOON + idle_life.BORED_AFTER)
    bored = [b for b in beats(sent) if b["move"] == "bounce"]
    assert len(bored) == 2                           # one at once, the next two hours on
    assert all(b["line"] for b in bored)
    with active_user_profile_context(A):
        stm.save("userA", "userA", "صباح الخير", "صباح النور")
        last = idle_life._state()["last_talk"]
    assert idle_life.as_utc(last) > datetime.now(timezone.utc) - timedelta(minutes=1)


def birthday(brain_db, **args):  # noqa: F811
    from app.brain import tools
    from app.brain.ctx import TurnCtx
    with active_user_profile_context(A):
        return tools.execute("birthday_set", args, TurnCtx(user_id="userA"))


def test_the_tabular_islamic_calendar_lands_on_the_known_days():
    from datetime import date
    assert idle_glances.hijri(date(2026, 2, 18)) == (1447, 9, 1)      # Ramadan 1447
    assert idle_glances.hijri(date(2026, 3, 20)) == (1447, 10, 1)     # Eid al-Fitr
    assert idle_glances.hijri(date(2026, 5, 27)) == (1447, 12, 10)    # Eid al-Adha
    assert idle_glances.hijri(date(2027, 2, 8)) == (1448, 9, 1)


def test_his_birthday_is_kept_and_celebrated_on_the_day(sent, brain_db):  # noqa: F811
    assert birthday(brain_db, month=2, day=30)["ok"] is False
    got = birthday(brain_db, month=12, day=20)
    assert got["ok"] and got["reply"] == "حفظت عيد ميلادك: ٢٠ كانون الأول."
    run(brain_db, 8 * 60, start=NOON + timedelta(days=4))
    party = [b for b in beats(sent) if b["move"] == "party"]
    assert len(party) >= len(beats(sent)) // 4 and all(b["line"] == "عيد ميلاد سعيد!" for b in party)
    sent.clear()
    run(brain_db, 8 * 60, start=NOON + timedelta(days=5))
    assert all(b["move"] != "party" for b in beats(sent))


def test_the_week_before_his_birthday_a_glance_counts_down(brain_db, monkeypatch):  # noqa: F811
    with active_user_profile_context(A):
        assert glance({"birthday": {"month": 12, "day": 20}}, "birthday", CAIRO_10AM,
                      monkeypatch)["line"] == "باقي ٤ أيام لعيد ميلادك"
        assert glance({"birthday": {"month": 12, "day": 17}}, "birthday", CAIRO_10AM,
                      monkeypatch)["line"] == "بكرا عيد ميلادك!"
        assert glance({"birthday": {"month": 1, "day": 30}}, "birthday", CAIRO_10AM,
                      monkeypatch)["glance"] != "birthday"


def test_he_can_have_her_forget_his_birthday(sent, brain_db):  # noqa: F811
    birthday(brain_db, month=12, day=16)
    assert birthday(brain_db, clear=True)["cleared"] is True
    run(brain_db, 4 * 60)
    assert all(b["move"] != "party" for b in beats(sent))


@pytest.mark.parametrize("day, move, line", [
    (datetime(2027, 2, 15, 8, 0, tzinfo=timezone.utc), "crescent", "رمضان كريم"),
    (datetime(2026, 3, 21, 8, 0, tzinfo=timezone.utc), "crescent", "عيد مبارك!"),
    (datetime(2026, 5, 28, 8, 0, tzinfo=timezone.utc), "crescent", "عيد مبارك!"),
    (datetime(2027, 1, 1, 8, 0, tzinfo=timezone.utc), "party", "سنة سعيدة!"),
])
def test_ramadan_the_eids_and_new_year_get_their_look(sent, brain_db, day, move, line):  # noqa: F811
    brain_db["sandy_nodes"].update_many({}, {"$set": {"paired_at": day - timedelta(days=30)}})
    run(brain_db, 8 * 60, start=day)
    looks = [b for b in beats(sent) if b["move"] == move]
    assert len(looks) >= len(beats(sent)) // 4 and all(b["line"] == line for b in looks)


def test_never_two_glances_in_a_row(sent, brain_db, monkeypatch):  # noqa: F811
    # From his live log (16 Dec): «peek» twice running. A glance always wins its roll here.
    monkeypatch.setattr(idle_life, "GLANCE_SHARE", 1.0)
    run(brain_db, 240)
    moves = [b["move"] for b in beats(sent)]
    assert "peek" in moves
    assert all(not (a == b == "peek") for a, b in zip(moves, moves[1:]))


def test_the_log_says_a_minute_of_radio_is_a_hum_not_an_empty_beat(sent, brain_db, caplog):  # noqa: F811
    # From his live log (16 Dec): «beat=None sent=1» was the radio's hum, read as an empty beat.
    import logging
    idle_life.tick(brain_db, now=NOON, rng=random.Random(1))
    with active_user_profile_context(A):
        radio_store.start(STATION, "robot", node_id=MINE)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app.features.idle_life"):
        run(brain_db, 3, start=NOON + timedelta(minutes=1))
    lines = [r.getMessage() for r in caplog.records if "[idle] user=" in r.getMessage()]
    assert lines and all("beat=None" not in ln for ln in lines)
    assert any("beat=- hum=1 sent=0" in ln for ln in lines)


def test_talking_to_her_before_her_first_minute_does_not_make_her_old_moves_news(sent, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        idle_life.heard("userA", NOON)
    run(brain_db, 40)
    from app.brain import lang
    news = {lang.PHRASES["idle_learned"][k] for k in ("ar", "en")}
    assert beats(sent) and not [b for b in beats(sent) if b["line"] in news]


def test_two_first_writes_at_once_leave_one_row(brain_db, monkeypatch):  # noqa: F811
    idle_life.init_idle_life(brain_db)
    with active_user_profile_context(A):
        real, once = idle_life._coll(), []

        class Racing:
            def update_one(self, query, change, upsert=False):
                if upsert and not once:
                    once.append(1)
                    real.update_one({}, {"$set": {"off": True}}, upsert=True)
                    from pymongo.errors import DuplicateKeyError
                    raise DuplicateKeyError("user_id")
                return real.update_one(query, change, upsert=upsert)
        monkeypatch.setattr(idle_life, "_coll", lambda: Racing())
        idle_life._save(last_talk=NOON)
    [row] = brain_db["sandy_idle_life"].find({"user_id": "userA"})
    assert row["off"] is True and row["last_talk"]

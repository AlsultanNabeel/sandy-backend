"""He controls her moves between tasks from every place (16 Dec 2026).

His rule: every feature, however small, is his to control from the app, the chat, the call and
the robot. Her moves between tasks keep their settings in one place (`idle_life`, the account's
`sandy_idle_life` row): on or off, how often (`PACES`), quiet for a while, and a move played now;
the chat and the call reach it through one tool (`idle_moves`), the app through `/api/idle`, so
every place sees the same thing.
"""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, brain_db  # noqa: F401 (fixture)
from test_idle_life import MINE, NOON, STATION, beats, run, sent  # noqa: F401 (fixture)

from app.brain import tools
from app.brain.ctx import TurnCtx
from app.features import idle_life, idle_moves, radio_store
from app.utils.user_profiles import active_user_profile_context


def tool(**args):
    with active_user_profile_context(A):
        return tools.execute("idle_moves", args, TurnCtx(user_id="userA"))


def mine(fn, *a, **kw):
    with active_user_profile_context(A):
        return fn(*a, **kw)


def test_off_holds_every_beat_and_the_hum_and_on_brings_them_back(sent, brain_db):  # noqa: F811
    mine(idle_life.configure, on=False)
    run(brain_db, 30)
    with active_user_profile_context(A):
        radio_store.start(STATION, "robot", node_id=MINE)
    run(brain_db, 3, start=NOON + timedelta(minutes=30))
    assert beats(sent) == []
    mine(idle_life.configure, on=True)
    run(brain_db, 2, start=NOON + timedelta(minutes=40))
    assert beats(sent) and beats(sent)[0]["move"] == "hum"


@pytest.mark.parametrize("pace,most,least", [("calm", 30, 15), ("lively", 120, 50)])
def test_the_pace_sets_how_often(sent, brain_db, pace, most, least):  # noqa: F811
    mine(idle_life.configure, pace=pace)
    run(brain_db, 120)
    assert least <= len(beats(sent)) <= most


def test_an_unknown_pace_is_refused(brain_db):  # noqa: F811
    with pytest.raises(ValueError):
        mine(idle_life.configure, pace="frantic")


def test_quiet_for_a_while_then_she_moves_again(sent, brain_db):  # noqa: F811
    mine(idle_life.configure, mute_minutes=60, now=NOON)
    run(brain_db, 59)
    assert beats(sent) == []
    run(brain_db, 30, start=NOON + timedelta(minutes=60))
    assert beats(sent)
    mine(idle_life.configure, mute_minutes=60, now=NOON + timedelta(minutes=90))
    mine(idle_life.configure, unmute=True)
    sent.clear()
    run(brain_db, 15, start=NOON + timedelta(minutes=91))
    assert beats(sent)


def test_a_move_now_by_name_or_any(sent, brain_db):  # noqa: F811
    assert mine(idle_life.play, "userA", "sneeze") == ("ok", "sneeze")
    assert beats(sent) == [{"move": "sneeze", "line": "", "ms": idle_life.SHOW_MS}]
    status, move = mine(idle_life.play, "userA", None, rng=random.Random(3))
    assert status == "ok" and move in idle_moves.QUIRKS
    assert mine(idle_life.play, "userA", "backflip")[0] == "unknown"
    mine(idle_life.configure, on=False)
    assert mine(idle_life.play, "userA", "wink")[0] == "ok"   # he asked: off is for her own moves


def test_a_locked_move_says_when_it_comes(sent, brain_db):  # noqa: F811
    brain_db["sandy_nodes"].update_many({}, {"$set": {"paired_at": datetime.now(timezone.utc)}})
    assert mine(idle_life.play, "userA", "nod")[0] == "locked"
    assert beats(sent) == []


def test_no_robot_no_move(sent, brain_db):  # noqa: F811
    brain_db["sandy_nodes"].update_many({}, {"$set": {"online": False}})
    assert mine(idle_life.play, "userA", "wink")[0] == "no_robot"


def test_settings_show_every_place_the_same_state(sent, brain_db):  # noqa: F811
    mine(idle_life.configure, pace="lively", mute_minutes=30, now=NOON)
    mine(idle_life.set_birthday, 11, 3)
    got = mine(idle_life.settings, "userA", now=NOON)
    assert got["on"] is True and got["pace"] == "lively" and got["robot"] is True
    assert got["muted_until"] == NOON + timedelta(minutes=30)
    assert got["birthday"] == {"month": 11, "day": 3} and got["coming"] is None
    assert [m["name"] for m in got["moves"]] == list(idle_moves.QUIRKS)
    assert all(m["unlocked"] for m in got["moves"]) and got["days"] == 30
    first = got["moves"][0]
    assert set(first) == {"name", "day", "unlocked"}


def test_the_chat_and_the_call_reach_the_same_settings(sent, brain_db):  # noqa: F811
    assert tool(action="off")["ok"] and mine(idle_life.settings, "userA")["on"] is False
    assert tool(action="on")["ok"] and mine(idle_life.settings, "userA")["on"] is True
    assert tool(action="pace", pace="calm")["pace"] == "calm"
    assert tool(action="pace", pace="frantic")["ok"] is False
    assert tool(action="mute", minutes=45)["ok"]
    assert mine(idle_life.settings, "userA")["muted_until"] is not None
    assert tool(action="unmute")["ok"] and mine(idle_life.settings, "userA")["muted_until"] is None
    played = tool(action="play", move="giggle")
    assert played["ok"] and played["move"] == "giggle" and beats(sent)[-1]["move"] == "giggle"
    assert tool(action="play", move="backflip")["ok"] is False
    status = tool(action="status")
    assert status["ok"] and status["on"] is True and status["pace"] == "calm"
    assert len(status["moves"]) == len(idle_moves.QUIRKS)


def test_the_tool_needs_the_switch(sent, brain_db, monkeypatch):  # noqa: F811
    assert "idle_moves" in {t["function"]["name"] for t in tools.openai_tools("userA")}
    monkeypatch.setenv("SANDY_FLAGS", '{"idle_life": []}')   # on by default: off only when set
    assert "idle_moves" not in {t["function"]["name"] for t in tools.openai_tools("userA")}
    assert tool(action="off")["ok"] is False


def test_the_call_has_the_tool_on_the_robot_and_in_the_app(sent, brain_db):  # noqa: F811
    from app.brain import voice
    for end_call in (False, True):
        assert "idle_moves" in {d["name"] for d in voice.declarations(end_call, "userA")}


@pytest.mark.parametrize("moment,move", [
    ("bored", "bounce"), ("welcome", "welcome"), ("waiting", "look_door"), ("clock", "peek"),
    ("date", "peek"), ("birthday", "party"), ("new_year", "party"), ("ramadan", "crescent"),
    ("eid", "crescent"), ("learned", None)])
def test_he_can_try_each_of_her_moments_now(sent, brain_db, moment, move):  # noqa: F811
    status, shown = mine(idle_life.try_moment, "userA", moment)
    assert (status, shown) == ("ok", moment)
    got = beats(sent)
    assert len(got) == 1 and got[0]["line"]
    if move:
        assert got[0]["move"] == move
    else:
        assert got[0]["move"] in idle_moves.QUIRKS
    assert mine(idle_life.settings, "userA")["coming"] is None   # a try changes nothing of his


def test_a_moment_with_nothing_to_say_and_an_unknown_one(sent, brain_db):  # noqa: F811
    assert mine(idle_life.try_moment, "userA", "next")[0] == "empty"   # no reminder ahead
    assert mine(idle_life.try_moment, "userA", "backflip")[0] == "unknown"
    assert beats(sent) == []
    assert set(idle_life.MOMENTS) >= {"bored", "welcome", "clock", "birthday", "eid"}


def test_the_chat_and_the_call_try_a_moment(sent, brain_db):  # noqa: F811
    got = tool(action="try", moment="bored")
    assert got["ok"] and beats(sent)[-1]["move"] == "bounce"
    assert tool(action="try", moment="backflip")["ok"] is False


def test_moves_on_ends_a_quiet_he_asked_for(sent, brain_db):  # noqa: F811
    assert tool(action="mute", minutes=60)["ok"] and tool(action="on")["ok"]
    assert mine(idle_life.settings, "userA")["muted_until"] is None


def test_a_no_sent_as_a_word_clears_no_birthday(sent, brain_db):  # noqa: F811
    with active_user_profile_context(A):
        out = tools.execute("birthday_set", {"clear": "false", "month": 6, "day": 6}, TurnCtx(user_id="userA"))
    assert out["ok"] and mine(idle_life.settings, "userA")["birthday"] == {"month": 6, "day": 6}

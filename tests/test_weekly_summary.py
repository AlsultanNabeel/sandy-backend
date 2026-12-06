"""The weekly summary (`features/weekly_summary.py`, phase five, behind the `routines` switch): one
row an account, on the day and at the hour he chose, from the Suggestions screen or by talk;
never made by the schedule tool or route; in both languages, each account seeing only its own."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401

from app.blocks import schedules
from app.brain import lang, tools
from app.brain.ctx import TurnCtx
from app.features import weekly_summary as W
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context

# A Wednesday morning, on his clock.
NOW = datetime(2026, 12, 2, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def on(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"routines": ["userA", "userB"]}')
    for uid in ("userA", "userB"):
        brain_db["sandy_users"].insert_one({"_id": uid, "language": "ar"})
    return brain_db


def _set(weekday, at, profile=A, now=NOW):
    with active_user_profile_context(profile):
        return W.set_to(weekday, at, now=now)


def _setting(profile=A):
    with active_user_profile_context(profile):
        return W.setting()


def _rows(db):
    return list(db["sandy_schedules"].find({"kind": W.KIND}))


# ── his choice of day and time ──────────────────────────────────────────────

def test_one_row_an_account_on_the_day_and_hour_he_chose(on):
    assert _setting() == {"on": False, "weekday": None, "at": None}
    assert _set(6, "18:00") == {"on": True, "weekday": 6, "at": "18:00"}
    assert _set(1, "09:30") == {"on": True, "weekday": 1, "at": "09:30"}
    rows = _rows(on)
    assert len(rows) == 1 and rows[0]["recurrence"] == "FREQ=WEEKLY"
    with active_user_profile_context(A):
        local = schedules.get(rows[0]["_id"])["fire_at"].replace(tzinfo=timezone.utc).astimezone(USER_TZ)
    assert local > NOW and local.isoweekday() % 7 + 1 == 1 and (local.hour, local.minute) == (9, 30)


def test_off_takes_it_away(on):
    _set(6, "18:00")
    with active_user_profile_context(A):
        assert W.turn_off() == {"on": False, "weekday": None, "at": None}
    assert _rows(on) == []


@pytest.mark.parametrize("weekday,at,code", [(0, "18:00", "bad_day"), (8, "18:00", "bad_day"),
                                             (3, "25:00", "bad_time"), (3, "6pm", "bad_time")])
def test_a_day_or_time_that_is_none_is_refused(on, weekday, at, code):
    with pytest.raises(W.Refused) as caught:
        _set(weekday, at)
    assert caught.value.code == code and _rows(on) == []


def test_each_account_has_its_own(on):
    _set(6, "18:00")
    assert _setting(B)["on"] is False
    _set(2, "07:00", profile=B)
    assert _setting() == {"on": True, "weekday": 6, "at": "18:00"}
    assert len(_rows(on)) == 2


def test_the_schedule_tool_never_makes_one(on):
    names = [t["function"]["name"] for t in tools.openai_tools("userA")]
    schedule = next(t["function"] for t in tools.openai_tools("userA") if t["function"]["name"] == "schedule")
    assert W.KIND not in schedule["parameters"]["properties"]["kind"]["enum"] and names
    with active_user_profile_context(A):
        out = tools.execute("schedule", {"kind": W.KIND, "text": "x", "when": "بكرا الساعة ٦"},
                            TurnCtx(user_id="userA"))
    assert not out.get("ok") and _rows(on) == []


# ── by talk ─────────────────────────────────────────────────────────────────

def _talk(language="ar", profile=A, **args):
    with active_user_profile_context(profile), lang.using(language):
        return tools.execute("weekly_summary_set", args, TurnCtx(user_id=profile["chat_id"]))


@pytest.mark.parametrize("language", ["ar", "en"])
def test_by_talk_he_sets_it_moves_it_and_turns_it_off(on, language):
    out = _talk(language, weekday=6, at="١٨:٠٠")
    with lang.using(language):
        said = lang.say("weekly_on", day=lang.say("routine_day_6"), time=lang.clock(18, 0))
    assert out["ok"] and out["reply"] == said
    assert _setting() == {"on": True, "weekday": 6, "at": "18:00"}
    assert _talk(language, at="9")["ok"]                       # the day he had stays
    assert _setting() == {"on": True, "weekday": 6, "at": "09:00"}
    out = _talk(language, off=True)
    assert out["ok"] and out["reply"] == lang.PHRASES["weekly_off"][language]
    assert _setting()["on"] is False


@pytest.mark.parametrize("language", ["ar", "en"])
def test_by_talk_without_a_day_or_a_time_she_asks(on, language):
    out = _talk(language, at="18:00")
    assert not out.get("ok") and out["reply"] == lang.PHRASES["weekly_ask"][language]
    out = _talk(language, weekday=6, at="six")
    assert not out.get("ok") and out["reply"] == lang.PHRASES["weekly_bad_time"][language]
    assert _rows(on) == []


def test_by_talk_only_with_the_switch(on, monkeypatch):
    assert "weekly_summary_set" in {t["function"]["name"] for t in tools.openai_tools("userA")}
    assert "weekly_summary_set" in {d["name"] for d in tools.declarations("userA")}
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert "weekly_summary_set" not in {t["function"]["name"] for t in tools.openai_tools("userA")}
    assert not _talk(weekday=6, at="18:00").get("ok") and _rows(on) == []

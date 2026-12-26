"""Reminders by talk: a repeat on chosen days, one ring moved without its series, a message to his
future self, and what the reply says of the time."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import schedules
from app.brain import lang, tools
from app.brain import when as W
from app.brain.ctx import TurnCtx
from app.utils import ltm_crypto
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def his(brain_db):  # noqa: F811
    with active_user_profile_context(A), lang.using("ar"):
        yield brain_db


def _run(name, message="", **args):
    return tools.execute(name, args, TurnCtx(user_id="userA", message=message))


def _at(row_id):
    return W.aware_utc(schedules.get(row_id)["fire_at"])


def _pending():
    return schedules.list_schedules("reminder", status="pending")


def test_two_days_in_one_repeat_are_both_kept_and_said(his):
    out = _run("schedule", text="الجيم", when="الساعة 8 الصبح", recurrence="كل اتنين واربعا")
    row = schedules.get(out["id"])
    assert row["recurrence"] == "FREQ=WEEKLY;BYDAY=MO,WE"
    assert _at(out["id"]).astimezone(USER_TZ).weekday() in (0, 2)
    assert "كل الاثنين والأربعاء" in out["reply"]


def test_the_time_is_said_as_people_say_it(his):
    out = _run("schedule", text="الدوا", when="بكرا الساعة 9 الصبح")
    assert out["reply"] == "تمام، بذكّرك «الدوا» بكرا ٩ الصبح ⏰"
    with lang.using("en"):
        out = _run("schedule", text="pills", when="tomorrow at 9am")
        assert out["reply"] == "OK, I'll remind you «pills» tomorrow at 9 AM ⏰"


@pytest.mark.parametrize("args", [
    {"text": "", "when": "بكرا الساعة 9"}, {"kind": "scene", "text": "x", "when": "بكرا الساعة 9"},
    {"kind": "daily_nudge", "text": "x", "when": "بكرا الساعة 9"}, {"text": "x", "in_minutes": 10 ** 9},
])
def test_a_reminder_of_nothing_or_of_no_such_time_is_not_saved(his, args):
    assert not _run("schedule", **args)["ok"]
    assert his["sandy_schedules"].count_documents({}) == 0


def test_later_on_a_repeat_that_has_not_rung_moves_this_ring_only(his):
    first = (datetime.now(timezone.utc) + timedelta(hours=2)).replace(second=0, microsecond=0)
    sid = schedules.add("reminder", "فيتامين", first, recurrence="FREQ=DAILY")
    out = _run("schedule_update", id=sid, shift_minutes=10)
    assert out["ok"] and "هالمرة بس" in out["reply"]
    assert _at(sid) == first + timedelta(days=1) and schedules.get(sid)["recurrence"] == "FREQ=DAILY"
    copy = [r for r in _pending() if r["id"] != sid]
    assert [(W.aware_utc(r["fire_at"]), r["recurrence"]) for r in copy] == [(first + timedelta(minutes=10), "")]


@pytest.mark.parametrize("rule", ["", "FREQ=DAILY"])
def test_a_reminder_is_never_brought_forward_past_now(his, rule):
    at = datetime.now(timezone.utc).replace(microsecond=0) + timedelta(minutes=30)
    sid = schedules.add("reminder", "الاجتماع", at, recurrence=rule)
    out = _run("schedule_update", id=sid, shift_minutes=-60)
    assert not out["ok"] and out["reply"] == lang.say("time_gone")
    assert _at(sid) == at and len(_pending()) == 1


def test_a_new_repeat_moves_the_reminder_onto_its_days(his):
    sid = schedules.add("reminder", "الجيم", datetime.now(timezone.utc) + timedelta(hours=1))
    day = (datetime.now(USER_TZ).weekday() + 3) % 7
    assert _run("schedule_update", id=sid, recurrence=f"FREQ=WEEKLY;BYDAY={'MO TU WE TH FR SA SU'.split()[day]}")["ok"]
    assert _at(sid).astimezone(USER_TZ).weekday() == day


def test_a_message_to_his_future_self_is_sealed_and_is_his_to_move_or_cancel(his, monkeypatch):
    monkeypatch.setattr("app.brain.tools_schedules.encrypt_field", lambda t: f"sealed:{t[::-1]}")
    monkeypatch.setattr("app.brain.tools_schedules.decrypt_field", lambda t: t.removeprefix("sealed:")[::-1])
    out = _run("schedule", kind="message_to_future_self", text="لا تنسى حالك", when="بكرا الساعة 9 الصبح")
    row = schedules.get(out["id"])
    assert "حالك" not in row["text"] and row["payload"] == {"encrypted": True}
    assert "حالك" not in out["reply"] and "بكرا ٩ الصبح" in out["reply"]
    moved = _run("schedule_update", match_text="رسالتي لنفسي", when="بكرا الساعة 10 الصبح")
    assert moved["ok"] and _at(out["id"]).astimezone(USER_TZ).hour == 10
    gone = _run("schedule_cancel", match_text="لا تنسى حالك")
    assert gone["ok"] and "حالك" not in gone["reply"]
    assert schedules.get(out["id"])["status"] == "cancelled"


def test_a_wake_up_every_day_is_in_the_morning(his):
    out = _run("schedule", "صحيني كل يوم 6 الا ربع", text="الصحيان", when="6 الا ربع", recurrence="daily", important=True)
    assert out["when"].endswith("05:45")

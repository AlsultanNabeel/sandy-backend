"""What shows only when one message builds on the one before it (whole conversations tried on
27 Dec 2026): a repeat changed and changed again, a day let go from it, an undo taken back, a day
counted from something of his, and a picture asked about with no name for it."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import changes, entries, items, schedules
from app.brain import lang, said_with, tools
from app.brain import when as W
from app.brain.ctx import TurnCtx
from app.utils import calendar_date
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context

BYDAY = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
NAMES = ("الاتنين", "التلاتا", "الأربعا", "الخميس", "الجمعة", "السبت", "الأحد")


@pytest.fixture
def his(brain_db, monkeypatch):  # noqa: F811
    # The clock words are the code's to read: a model asked here would hide what it cannot.
    monkeypatch.setattr(W, "_parse_with_model", lambda text: None)
    with active_user_profile_context(A), lang.using("ar"):
        yield brain_db


def _run(name, ctx=None, **args):
    ctx = ctx or TurnCtx(user_id="userA", turn_id=f"t{datetime.now().timestamp()}")
    with changes.recording(ctx.turn_id):
        return tools.execute(name, args, ctx)


def _pending():
    return schedules.list_schedules("reminder", status="pending")


def _local(row):
    return W.aware_utc(row["fire_at"]).astimezone(USER_TZ)


def _soonest(weekdays, hour, minute=0):
    now = datetime.now(USER_TZ)
    days = (now.replace(hour=hour, minute=minute, second=0, microsecond=0) + timedelta(days=n) for n in range(9))
    return next(d for d in days if d > now and d.weekday() in weekdays)


# ── a day in his words ───────────────────────────────────────────────────────

@pytest.mark.parametrize("said", [
    "ليلة السفر ٩ المسا", "ليلة السفر الساعة 9 المسا", "قبل العيد الساعة 5", "بعد الامتحان الساعة 6",
    "يوم العرس الساعة 7 المسا", "the night before the trip at 9pm", "بشباط الساعة 5", "in February at 5pm"])
def test_an_hour_on_a_day_she_does_not_know_is_not_todays(his, said):
    assert W.parse_when(said) is None and W.parse_when(said, due=True) is None
    out = _run("schedule", kind="reminder", text="أشحن السماعة", when=said)
    assert not out["ok"] and "work out" in out["error"] and not _pending()


@pytest.mark.parametrize("said", [
    "بعد الدوام الساعة 6", "قبل النوم الساعة 11 بالليل", "بعد العشا الساعة 9 المسا", "بعد ما أرجع الساعة 6",
    "يوم الجمعة الساعة 5", "ليلة الخميس الساعة 9 المسا", "بكرا قبل الاجتماع الساعة 9", "صباح بكرا الساعة 8",
    "قبل السفر يوم الأربعا الساعة 5", "بعد يوم الساعة 5"])
def test_a_day_that_is_known_is_still_read(said):
    assert not W.by_another(said)


@pytest.mark.parametrize("said, hour", [
    ("بكرا بعد ٦", 18), ("بعد ٦ بكرا", 18), ("بكرا بعد ٦ المسا", 18), ("بكرا بعد الساعة ٨ الصبح", 8),
    ("الجمعة بعد 3", 15)])
def test_after_an_hour_is_that_hour(his, said, hour):
    at = W.parse_when(said, due=True).astimezone(USER_TZ)
    assert (at.hour, at.minute) == (hour, 0) and at.date() > datetime.now(USER_TZ).date()


@pytest.mark.parametrize("said", ["بعد 6 ساعات", "بكرا بعد 6 ساعات", "بعد 10 دقايق", "بعد 3 ايام"])
def test_after_a_count_is_not_an_hour(said):
    assert not W._AFTER_HOUR.search(said)


def test_a_task_for_today_is_due_today(his):
    """«مهمة لليوم» was refused and then kept with no day at all."""
    assert _run("list_add", list="tasks", text="أبعت الرد", due="اليوم")["ok"]
    [row] = items.list_items("tasks")
    assert W.aware_utc(row["due"]).astimezone(USER_TZ).date() == datetime.now(USER_TZ).date()


@pytest.mark.parametrize("said, day", [
    ("آخر كانون التاني", date(2027, 1, 31)), ("اخر شباط", date(2027, 2, 28)), ("آخر شهر شباط 2028", date(2028, 2, 29)),
    ("نص كانون الثاني", date(2027, 1, 15)), ("أول شباط", date(2027, 2, 1)), ("end of January", date(2027, 1, 31)),
    ("15 كانون التاني", date(2027, 1, 15))])
def test_a_part_of_a_named_month_is_its_day(said, day):
    now = datetime(2026, 12, 27, 18, tzinfo=USER_TZ)
    assert W.parse_day(said, now) == day


def test_the_end_of_a_month_with_an_hour_is_not_tomorrow():
    now = datetime(2026, 12, 27, 18, tzinfo=USER_TZ)
    assert W._clock("آخر كانون الثاني الساعة 5", now).astimezone(USER_TZ) == datetime(2027, 1, 31, 17, tzinfo=USER_TZ)


@pytest.mark.parametrize("said", ["the first of march", "you may go at 5", "مع اب احمد الساعة 5"])
def test_a_word_that_is_also_a_month_is_not_one(said):
    assert not calendar_date.month_alone(said)

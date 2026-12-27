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


# ── a repeat ─────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("first", range(7))
def test_a_repeat_on_two_days_starts_on_the_nearer_one(his, first):
    """«كل أحد وأربعا» was read as the next Sunday, and the Wednesday before it was missed."""
    days = [first, (first + 3) % 7]
    said = f"كل {NAMES[days[0]]} و{NAMES[days[1]]}"
    rule = "RRULE:FREQ=WEEKLY;BYDAY=" + ",".join(BYDAY[d] for d in days)
    _run("schedule", kind="reminder", text="اجتماع", when=f"{said} الساعة ١٠ الصبح", recurrence=rule)
    assert _local(_pending()[0]) == _soonest(days, 10)


def test_a_repeat_with_a_start_of_its_own_keeps_it(his):
    day = datetime.now(USER_TZ).date() + timedelta(days=20)
    rule = f"FREQ=WEEKLY;BYDAY={BYDAY[day.weekday()]}"
    _run("schedule", kind="reminder", text="دورة", when=f"{day} 10:00", recurrence=rule)
    assert _local(_pending()[0]).date() == day


@pytest.mark.parametrize("new", range(7))
def test_other_days_for_a_repeat_count_from_now(his, new):
    """The day he put in was left out until the week after the ring the old days had."""
    old = (datetime.now(USER_TZ).weekday() + 6) % 7
    _run("schedule", kind="reminder", text="اجتماع", when=f"كل {NAMES[old]} الساعة ١٠ الصبح",
         recurrence=f"FREQ=WEEKLY;BYDAY={BYDAY[old]}")
    _run("schedule_update", match_text="اجتماع", recurrence=f"كل {NAMES[new]}")
    assert _local(_pending()[0]) == _soonest([new], 10)


def test_a_repeat_made_daily_rings_on_the_next_day(his):
    day = (datetime.now(USER_TZ).weekday() + 5) % 7
    _run("schedule", kind="reminder", text="الدوا", when=f"كل {NAMES[day]} الساعة ١٠ الصبح",
         recurrence=f"FREQ=WEEKLY;BYDAY={BYDAY[day]}")
    _run("schedule_update", match_text="الدوا", recurrence="daily")
    assert _local(_pending()[0]) == _soonest(range(7), 10)


def _meeting():
    _run("schedule", kind="reminder", text="اجتماع", when="الساعة ١٠ الصبح", recurrence="كل اتنين واربعا")


def test_every_ring_moves_when_he_changes_its_hour(his):
    _meeting()
    _run("schedule_update", match_text="اجتماع", shift_minutes=-15, every_time=True)
    [row] = _pending()
    assert row["recurrence"] == "FREQ=WEEKLY;BYDAY=MO,WE" and _local(row) == _soonest([0, 2], 9, 45)


def test_one_ring_moved_and_then_all_of_them_leaves_one_reminder(his):
    """In one turn she moved this ring alone, saw it was not what he asked, and moved the series:
    both stayed, and he would have been reminded twice."""
    _meeting()
    ctx = TurnCtx(user_id="userA", turn_id="one")
    row_id = _pending()[0]["id"]
    _run("schedule_update", ctx, id=row_id, shift_minutes=-15)
    assert len(_pending()) == 2
    _run("schedule_update", ctx, id=row_id, when="الساعة ٩:٤٥ الصبح", recurrence="كل اتنين واربعا")
    [row] = _pending()
    assert row["id"] == row_id and _local(row) == _soonest([0, 2], 9, 45)


def test_one_day_of_a_repeat_is_let_go_and_the_rest_ring(his):
    _meeting()
    [row] = _pending()
    first = _local(row)
    second = _soonest([2 if first.weekday() == 0 else 0], 10)
    third = first + timedelta(days=7)
    out = _run("schedule_update", match_text="اجتماع", skip_day=str(second.date()))
    assert out["ok"] and [_local(r) for r in _pending()] == [first, third]
    assert [bool(r["recurrence"]) for r in _pending()] == [False, True]


def test_the_next_day_of_a_repeat_let_go_leaves_the_series_alone(his):
    _meeting()
    first = _local(_pending()[0])
    assert _run("schedule_update", match_text="اجتماع", skip_day=str(first.date()))["ok"]
    [row] = _pending()
    assert _local(row) > first and row["recurrence"]


def test_a_day_it_does_not_ring_on_changes_nothing(his):
    _meeting()
    was = _pending()
    friday = _soonest([4], 10).date()
    assert not _run("schedule_update", match_text="اجتماع", skip_day=str(friday))["ok"]
    assert _pending() == was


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


# ── an undo taken back ───────────────────────────────────────────────────────

def test_what_two_undos_took_away_comes_back(his):
    _run("list_add", list="tasks", text="تحديث الموقع")
    _run("list_add", list="tasks", text="نسخ احتياطي")
    _run("undo"), _run("undo")
    assert not items.list_items("tasks")
    out = _run("undo", again=True, count=2)
    assert out["ok"] and {i["text"] for i in items.list_items("tasks")} == {"تحديث الموقع", "نسخ احتياطي"}
    _run("undo")                                    # and can be undone once more
    assert [i["text"] for i in items.list_items("tasks")] == ["تحديث الموقع"]


def test_an_edit_undone_and_wanted_after_all(his):
    i = items.add("tasks", "الموقع", due=datetime(2027, 1, 5, tzinfo=timezone.utc))
    _run("list_update", id=i, text="موقع نبض", due="2027-01-09 10:00")
    _run("undo")
    items.update(i, text="موقعي")                    # his own edit since stays
    assert _run("undo", again=True)["ok"]
    row = items.get(i)
    assert row["text"] == "موقعي" and row["due"].day == 9


def test_a_delete_undone_and_wanted_after_all(his):
    i = items.add("tasks", "الموقع")
    _run("list_delete", id=i)
    _run("undo")
    assert items.get(i)
    assert _run("undo", again=True)["ok"] and not items.get(i)
    _run("undo")
    assert items.get(i)["text"] == "الموقع"


def test_a_note_and_a_reminder_come_back_as_they_were(his):
    _run("remember", kind="note", text="رقم العقد ١٢")
    _run("schedule", kind="reminder", text="المكالمة", when="بكرا الساعة ٩ الصبح")
    was, rang = entries.list_entries("note"), _pending()
    _run("undo"), _run("undo")
    assert not entries.list_entries("note") and not _pending()
    assert _run("undo", again=True)["ok"] and _run("undo", again=True)["ok"]
    assert [e["text"] for e in entries.list_entries("note")] == [e["text"] for e in was]
    assert [(r["id"], r["fire_at"]) for r in _pending()] == [(r["id"], r["fire_at"]) for r in rang]


def test_an_undo_she_did_by_mistake_is_taken_back_in_the_same_reply(his):
    _run("list_add", list="tasks", text="الموقع")
    ctx = TurnCtx(user_id="userA", turn_id="the undo")
    assert tools.execute("undo", {}, ctx)["ok"] and not items.list_items("tasks")
    assert tools.execute("undo", {"again": True}, ctx)["ok"]
    assert [i["text"] for i in items.list_items("tasks")] == ["الموقع"]


def test_with_no_undo_there_is_nothing_to_take_back(his):
    _run("list_add", list="tasks", text="الموقع")
    assert not _run("undo", again=True)["ok"] and items.list_items("tasks")


def test_a_shop_he_says_in_another_script_can_be_picked_by_id(his):
    eid = entries.add("expense", "CARREFOUR EGYPT", {"amount": 300, "currency": "EGP"},
                      at=datetime.now(timezone.utc) - timedelta(days=1))
    out = _run("log_update", kind="expense", match_text="كارفور", text="كارفور")
    assert not out["ok"] and [r["id"] for r in out["newest"]] == [eid]
    assert _run("log_update", id=out["newest"][0]["id"], text="كارفور")["ok"]
    assert entries.get(eid)["text"] == "كارفور"


# ── the picture just sent ────────────────────────────────────────────────────

@pytest.mark.parametrize("message, asked", [
    ("كم كان سعر القهوة فيها؟", True), ("how much was the coffee on it?", True), ("شو مكتوب عليها", True),
    ("شو أخبار الشغل؟", False), ("شكراً", False), ("ارسميلي قطة فيها", False)])
def test_a_picture_just_sent_is_seen_again_when_he_points_at_it(monkeypatch, message, asked):
    monkeypatch.setattr(said_with.files, "get", lambda i: {"_id": i, "kind": "image", "data": b"x"})
    history = [{"role": "user", "content": "[صورة: r.png] (id=p1)"}, {"role": "assistant", "content": "سجّلتها"}]
    assert bool(said_with.earlier(message, history)) is asked
    later = history + [{"role": "user", "content": "كيفك"}, {"role": "assistant", "content": "منيحة"}]
    assert not said_with.earlier(message, later)

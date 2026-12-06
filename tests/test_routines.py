"""The night's routine scan (`features/routines.py`, phase five): the same request three times or
more, on different days at about the same hour (or on the same weekday), becomes one suggestion
of an existing tool, with no model called; a repeat already done on its own, the kinds that are
no request and an add taken back are not counted; each account reads only its own."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401
from cryptography.fernet import Fernet

from app.blocks import tasks
from app.features import routines, suggestions_store, trace_store
from app.utils import ltm_crypto
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context

# A Sunday night at three, on his clock (Cairo, the default zone).
NOW = datetime(2026, 12, 6, 3, 0, tzinfo=USER_TZ).astimezone(timezone.utc)


@pytest.fixture
def db(brain_db, monkeypatch):  # noqa: F811
    suggestions_store.init_suggestions_store(brain_db)
    monkeypatch.setattr(ltm_crypto, "_fernet", Fernet(Fernet.generate_key()))
    monkeypatch.setattr(ltm_crypto, "_init_attempted", True)
    monkeypatch.setenv("SANDY_FLAGS", '{"routines": ["userA", "userB"], "tasks": ["userA", "userB"]}')
    for uid in ("userA", "userB"):
        brain_db["sandy_users"].insert_one({"_id": uid})
    return brain_db


def _at(days_ago, hour, minute=0):
    local = NOW.astimezone(USER_TZ) - timedelta(days=days_ago)
    return local.replace(hour=hour, minute=minute).astimezone(timezone.utc)


_seq = {"n": 0}


def _event(db, at, label, *, uid="userA", lst="shopping", kind=None, source="chat", op="added",
           row=None, coll="sandy_items", after=None):
    _seq["n"] += 1
    row = row or f"row{_seq['n']}"
    db["sandy_events"].insert_one({"_id": f"e{_seq['n']}", "user_id": uid, "seq": _seq["n"], "at": at,
                                   "coll": coll, "op": op, "row": row, "kind": kind, "list": lst,
                                   "label": label, "after": after or {"text": label}, "source": source})
    return row


def _asked(at, name, args, request, uid="userA", ok=True):
    t = trace_store.Trace(uid, "chat")
    t.at = at
    t.add_tool(name, args, {"ok": ok})
    t.finish(request=request, reply="ok")


def _scan(profile=A):
    with active_user_profile_context(profile):
        routines.scan(profile["chat_id"], NOW)
        return suggestions_store.listed()


WEATHER = {"city": "رام الله"}


@pytest.mark.parametrize("language", ["ar", "en"])
def test_three_days_at_the_same_hour_make_one_suggestion(db, language):
    db["sandy_users"].update_one({"_id": "userA"}, {"$set": {"language": language}})
    for day, minute in ((1, 0), (2, 20), (3, 10)):
        _event(db, _at(day, 8, minute), "خبز" if language == "ar" else "bread")
    [row] = _scan()
    assert row["cadence"] == "daily" and row["at"] == "08:10" and row["status"] == "new"
    assert row["proposal"]["tool"] == "schedule" and row["proposal"]["args"]["kind"] == "reminder"
    from app.brain import lang
    assert row["proposal"]["args"]["text"] == lang.PHRASES["routine_reminder_add"][language].format(
        what="خبز" if language == "ar" else "bread")
    assert len(row["seen"]) == 3
    # A second night's scan keeps one row.
    assert len(_scan()) == 1


def test_two_days_make_none(db):
    for day in (1, 2):
        _asked(_at(day, 8), "weather", WEATHER, "شو الطقس برام الله؟")
    assert _scan() == []


def test_three_times_in_one_day_make_none(db):
    for minute in (0, 5, 10):
        _asked(_at(1, 8, minute), "weather", WEATHER, "شو الطقس برام الله؟")
    assert _scan() == []


def test_three_thursdays_make_a_weekly_one(db):
    # NOW is a Sunday; Thursdays are 3, 10 and 17 days back.
    for day in (3, 10, 17):
        _asked(_at(day, 18), "summarize", {"period": "week", "focus": "expense"}, "قديش صرفت هالأسبوع؟")
    [row] = _scan()
    assert row["cadence"] == "weekly" and row["weekday"] == 5
    assert row["at"] == "17:45"     # a read: a quarter hour before, so the answer is ready
    assert row["proposal"] == {"tool": "task_create", "args": {
        "title": "قديش صرفت هالأسبوع؟", "instructions": "قديش صرفت هالأسبوع؟", "every_minutes": 10080,
        "check_tool": "summarize", "check_args": {"focus": "expense"}, "tools": ["summarize"]}}


def test_times_far_apart_make_none(db):
    for day, hour in ((1, 8), (2, 13), (3, 20)):
        _asked(_at(day, hour), "weather", WEATHER, "شو الطقس برام الله؟")
    assert _scan() == []


def test_a_read_becomes_a_task_only_with_the_tasks_switch(db, monkeypatch):
    for day in (1, 2, 3):
        _asked(_at(day, 8), "weather", WEATHER, "شو الطقس برام الله؟")
    monkeypatch.setenv("SANDY_FLAGS", '{"routines": ["userA"]}')
    assert _scan() == []
    monkeypatch.setenv("SANDY_FLAGS", '{"routines": ["userA"], "tasks": ["userA"]}')
    [row] = _scan()
    assert row["proposal"]["tool"] == "task_create" and row["proposal"]["args"]["every_minutes"] == 1440
    assert row["proposal"]["args"]["check_args"] == WEATHER and row["at"] == "07:45"


def test_a_device_command_becomes_a_repeating_timed_command(db):
    for day in (1, 2, 3):
        _asked(_at(day, 22, 30), "device_control", {"device": "bedroom_ac", "action": "off"}, "طفّي المكيف")
    [row] = _scan()
    assert row["proposal"] == {"tool": "schedule", "args": {
        "kind": "reminder", "text": "bedroom_ac", "device": "bedroom_ac", "value": "off"}}
    assert row["at"] == "22:30"


def test_an_add_becomes_a_repeating_reminder_never_a_write(db):
    from app.blocks import items
    for day in (1, 2, 3):
        _event(db, _at(day, 9), "حليب")
    [row] = _scan()
    assert row["proposal"]["tool"] == "schedule"
    with active_user_profile_context(A):
        assert items.list_items("shopping") == []


def test_something_already_automated_is_not_suggested(db):
    for day in (1, 2, 3):
        _asked(_at(day, 8), "weather", WEATHER, "شو الطقس برام الله؟")
    with active_user_profile_context(A):
        tasks.add("الطقس", {"instructions": "الطقس", "probe": {"tool": "weather", "args": WEATHER},
                            "tools": ["weather"], "lang": "ar"}, every_minutes=1440,
                  first_at=NOW + timedelta(hours=5))
    assert _scan() == []


def test_system_writes_facts_moods_and_habits_are_no_routine(db):
    for day in (1, 2, 3):
        _event(db, _at(day, 8), "خبز", source="system")
        _event(db, _at(day, 9), "بحب القهوة", lst=None, kind="fact", coll="sandy_entries")
        _event(db, _at(day, 10), "زعلان", lst=None, kind="mood", coll="sandy_entries")
        _event(db, _at(day, 11), "رياضة", lst="habits")
        _event(db, _at(day, 12), "أسقي الزرع", lst="tasks", after={"text": "أسقي الزرع", "data": {"repeat": "daily"}})
    assert _scan() == []


def test_an_add_taken_back_is_not_counted(db):
    for day in (1, 2, 3):
        row = _event(db, _at(day, 8), "جبنة")
        if day == 2:
            _event(db, _at(day, 8, 5), "جبنة", op="removed", row=row)
    assert _scan() == []


def test_the_scan_calls_no_model(db, monkeypatch):
    from app.brain import background
    from app.integrations import openai_client

    def no(*_a, **_k):
        raise AssertionError("the scan called a model")
    monkeypatch.setattr(background, "call", no)
    monkeypatch.setattr(openai_client, "chat_fn", no)
    for day in (1, 2, 3):
        _asked(_at(day, 8), "weather", WEATHER, "شو الطقس برام الله؟")
        _event(db, _at(day, 9), "خبز")
    assert len(_scan()) == 2


def test_a_scan_runs_once_a_night_across_two_workers(db, monkeypatch):
    for day in (1, 2, 3):
        _event(db, _at(day, 8), "خبز")
    db["sandy_event_seq"].insert_many([{"_id": "userA", "n": 3}, {"_id": "userB", "n": 0}])
    ran = []
    real = routines.scan
    monkeypatch.setattr(routines, "scan", lambda uid, now=None, **k: ran.append(uid) or real(uid, now))
    # Two workers, the same minute at three on his clock: one scan.
    assert routines.scan_due(db, NOW) + routines.scan_due(db, NOW) == 2   # userA, userB once each
    assert sorted(ran) == ["userA", "userB"]
    # An hour later, or the next minute: nothing again tonight.
    assert routines.scan_due(db, NOW + timedelta(minutes=1)) == 0
    assert routines.scan_due(db, NOW + timedelta(hours=1)) == 0
    # Not at three: no scan.
    db["sandy_users"].update_many({}, {"$unset": {"routine_scanned": ""}})
    assert routines.scan_due(db, NOW + timedelta(hours=5)) == 0


def test_the_scan_reads_across_accounts_by_their_ids_only(db, monkeypatch):
    _event(db, _at(1, 8), "خبز", uid="userB")
    db["sandy_event_seq"].insert_one({"_id": "userB", "n": 1})
    _asked(NOW - timedelta(hours=2), "weather", WEATHER, "hi", uid="userA")
    assert routines.accounts_to_scan(db, NOW) == ["userA", "userB"]
    monkeypatch.setenv("SANDY_FLAGS", '{"routines": ["userB"]}')
    assert routines.accounts_to_scan(db, NOW) == ["userB"]


def test_a_scan_reads_only_its_own_events_and_traces(db):
    for day in (1, 2, 3):
        _event(db, _at(day, 8), "خبز", uid="userB")
        _asked(_at(day, 9), "weather", WEATHER, "شو الطقس برام الله؟", uid="userB")
    assert _scan(A) == []
    assert len(_scan(B)) == 2
    with active_user_profile_context(A):
        assert suggestions_store.listed() == []

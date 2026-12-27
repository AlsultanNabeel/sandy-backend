"""What he adds, changes, looks up or has summed up is told as it was kept: a detail with no place is
said, a value that means nothing is refused, and what is looked for is found however it is written."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from cryptography.fernet import Fernet

from app.blocks import entries, items, schedules
from app.blocks.kinds import KindError
from app.brain import lang, tools
from app.brain.ctx import TurnCtx
from app.utils import ltm_crypto
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def his(brain_db):  # noqa: F811
    brain_db["sandy_users"].insert_one({"_id": "userA", "currency": "ILS"})
    with active_user_profile_context(A), lang.using("ar"):
        yield brain_db


@pytest.fixture
def sealing(monkeypatch):
    monkeypatch.setattr(ltm_crypto, "_fernet", Fernet(Fernet.generate_key()))
    monkeypatch.setattr(ltm_crypto, "_init_attempted", True)


def _run(name, message="", **args):
    return tools.execute(name, args, TurnCtx(user_id="userA", message=message))


def _ago(**k):
    return datetime.now(timezone.utc) - timedelta(**k)


# ── lists ──

def test_a_note_on_a_shopping_item_is_kept(his):
    out = _run("list_add", list="shopping", text="زيت زيتون", data={"notes": "بس من عند ابو علي"})
    assert items.get(out["id"])["data"]["notes"] == "بس من عند ابو علي" and "not_kept" not in out
    again = _run("list_add", list="shopping", text="زيت زيتون", data={"notes": "قنينتين"})
    assert items.get(out["id"])["data"]["notes"] == "قنينتين" and "قنينتين" in again["reply"]


def test_a_detail_with_no_place_is_not_said_to_be_kept(his):
    out = _run("list_add", list="goals", text="أتعلم سباحة", data={"notes": "عند سامي"})
    assert out["ok"] and out["not_kept"] == ["notes"] and "NOT" in out["tell"]


def test_an_item_moves_to_another_list_with_what_that_list_holds(his):
    sid = _run("list_add", list="shopping", text="حليب", qty=2, data={"notes": "طازة"})["id"]
    out = _run("list_update", id=sid, move_to="tasks")
    row = items.get(sid)
    assert out["ok"] and row["list"] == "tasks" and row["data"] == {"notes": "طازة"} and out["not_kept"] == ["qty"]
    tid = items.add("tasks", "دوا", {"notes": "الصبح", "repeat": "daily"})
    assert items.update(tid, list_name="shopping") and items.get(tid)["data"] == {"notes": "الصبح"}


def test_a_habit_ticked_by_mistake_is_unticked(his):
    hid = items.add("habits", "رياضة")
    _run("list_update", id=hid, done=True)
    assert len(entries.list_entries("habit")) == 1
    out = _run("list_update", id=hid, done=False)
    assert out["ok"] and "شلت" in out["reply"] and entries.list_entries("habit") == []
    assert "أصلاً" in _run("list_update", id=hid, done=False)["reply"]


@pytest.mark.parametrize("name, data", [
    ("tasks", {"repeat": "yearly"}), ("tasks", {"repeat": "كل يومين"}), ("habits", {"days": [9]}),
    ("habits", {"time": "99:99"}), ("shopping", {"qty": -1})])
def test_a_value_that_would_do_nothing_is_refused(his, name, data):
    assert not _run("list_add", list=name, text="x", data=data)["ok"]
    with pytest.raises(KindError):
        items.add(name, "x", data)
    kept = items.add(name, "y")
    with pytest.raises(KindError):
        items.update(kept, data=data)


def test_a_repeat_said_in_words_is_kept_by_its_name(his):
    out = _run("list_add", list="tasks", text="رياضة", data={"repeat": "كل يوم"})
    assert items.get(out["id"])["data"]["repeat"] == "daily"
    assert not _run("list_update", id=out["id"], text="  ")["ok"] and items.get(out["id"])["text"] == "رياضة"


def test_a_no_sent_as_text_is_no(his):
    for _ in range(2):
        items.add("tasks", "اتصل بمحمود")
    out = _run("list_delete", list="tasks", match_text="اتصل بمحمود", all_matching="false")
    assert out.get("needs_choice") and len(items.list_items("tasks")) == 2
    assert _run("list_delete", list="tasks", match_text="اتصل بمحمود", all_matching="true").get("ok") is not None


# ── looking back ──

@pytest.mark.parametrize("asked", ["احمد", "أحمد", "المدرسه", "المدرسة", "٥", "5"])
def test_a_search_finds_a_word_however_its_letters_are_written(his, asked):
    entries.add("note", "موعد أحمد بالمدرسة الساعة 5")
    assert len(entries.list_entries(text=asked)) == 1
    items.add("tasks", "موعد أحمد بالمدرسة الساعة 5")
    assert len(items.list_items(text=asked)) == 1


def test_the_diary_is_sealed_and_still_found_and_read(his, sealing):
    eid = _run("remember", kind="journal", text="اليوم حكيت مع أمي")["id"]
    raw = his["sandy_entries"].find_one({"_id": eid})
    assert raw["text"].startswith("enc:") and raw["data"]["encrypted"] is True
    assert [e["id"] for e in entries.list_entries(text="امي")] == [eid] and entries.list_entries(text="ابوي") == []
    assert _run("recall", kind="journal")["rows"][0]["text"] == "اليوم حكيت مع أمي"
    assert _run("log_update", id=eid, text="حكيت مع أبوي")["ok"]
    assert entries.update(eid, data={"date": "2026-12-20"})       # a phone that sends no such mark
    row = entries.get(eid)
    assert row["text"].startswith("enc:") and row["data"] == {"date": "2026-12-20", "encrypted": True}
    assert ltm_crypto.decrypt_field(row["text"]) == "حكيت مع أبوي"


def test_a_range_that_cannot_be_read_is_not_answered_for_all_time(his):
    entries.add("expense", "قديم", {"amount": 50}, at=_ago(days=40))
    out = _run("recall", kind="expense", since="zzz")
    assert not out["ok"] and "since" in out["error"]
    assert not _run("recall", kind="expense", period="zzz")["ok"]
    assert _run("recall", kind="expense", since="قبل 3 ايام")["count"] == 0
    assert _run("recall", kind="expense", period="this_month")["ok"]


def test_a_reminder_that_rang_is_found_when_he_asks_of_it(his):
    for text, days in (("موعد الدكتور", 5), ("دوا الضغط", 20)):
        sid = schedules.add("reminder", text, _ago(days=days))
        his["sandy_schedules"].update_one({"_id": sid}, {"$set": {"status": "sent", "fired_at": _ago(days=days)}})
    [row] = _run("recall", query="موعد الدكتور")["rows"]
    assert row["text"] == "موعد الدكتور" and row["rang_at"]
    assert [r["text"] for r in _run("recall", rang=True, query="الضغط")["rows"]] == ["دوا الضغط"]
    assert _run("recall", rang=True)["rows"] == []


@pytest.mark.parametrize("focus", ["reading", "قراءة", "قراءتي", "قراءتي هالشهر"])
def test_a_summary_of_one_topic_by_its_everyday_word(his, focus):
    entries.add("reading", "كتاب", {"pages": 30})
    entries.add("expense", "قهوة", {"amount": 5, "currency": "ILS"})
    out = _run("summarize", period="month", focus=focus)
    assert [r["kind"] for r in out["rows"]] == ["reading"] and "spending" not in out


def test_a_long_log_does_not_push_tasks_and_reminders_out_of_a_summary(his):
    now = datetime.now(timezone.utc)
    his["sandy_entries"].insert_many([{"_id": f"e{i}", "user_id": "userA", "kind": "note", "text": f"n{i}",
                                       "data": {}, "at": now} for i in range(272)])
    items.add("tasks", "الإيجار")
    schedules.add("reminder", "الدوا", now)
    out = _run("summarize", period="today")
    assert out["count"] == 274 and len(out["rows"]) == 200 and "274" in out["left_out"]
    assert {"الإيجار", "الدوا"} <= {r["text"] for r in out["rows"]}


def test_forgetting_all_she_knows_says_the_people_stay(his, monkeypatch):
    entries.add("fact", "بحب القهوة")
    monkeypatch.setattr("app.features.people_store.listed", lambda n=1: [{"name": "سامي"}])
    ctx = TurnCtx(user_id="userA")
    ctx.confirmed = True
    out = tools.execute("log_delete", {"kind": "fact", "everything": True}, ctx)
    assert out["ok"] and "الأشخاص" in out["reply"]


@pytest.mark.parametrize("kind, field", [("expense", "category"), ("mood", "mood")])
def test_a_kind_of_spending_or_feeling_she_does_not_know_is_not_kept(his, kind, field):
    eid = entries.add(kind, "x", {"amount": 5, "currency": "ILS"} if kind == "expense" else {"mood": "sad"})
    assert not _run("log_update", id=eid, data={field: "zzz"})["ok"]
    if kind == "expense":
        out = _run("remember", "", kind="expense", text="y", data={"amount": 5, "category": "zzz"})
        assert "zzz" not in str(entries.get(out["id"])["data"])


def test_sleep_told_of_last_night_is_of_that_day_with_its_number(his):
    out = _run("remember", "نمت 5 ساعات امبارح", kind="health", text="نمت 5 ساعات امبارح",
               data={"metric": "sleep", "value": 5, "unit": "hours"})
    row = entries.get(out["id"])
    assert row["data"] == {"metric": "sleep", "value": 5, "unit": "hours"}
    day = row["at"].replace(tzinfo=timezone.utc).astimezone(USER_TZ).date()
    assert day == datetime.now(USER_TZ).date() - timedelta(days=1)

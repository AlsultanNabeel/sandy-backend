"""Undo takes back what she changed and nothing else: all of it, however much, and never what he
changed after her. What puts a delete back is written with the delete, or neither is."""
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from pymongo.errors import PyMongoError

from app.blocks import _base, changes, entries, events, items, schedules, tasks
from app.brain import tools
from app.brain.ctx import TurnCtx
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def his(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        yield brain_db


def _run(name, turn="", **args):
    with changes.recording(turn or _base.new_id()):
        return tools.execute(name, args, TurnCtx(user_id="userA", turn_id=turn))


def test_his_own_edit_after_hers_stays(his):
    i = items.add("tasks", "الدكتور", due=datetime(2027, 1, 5, tzinfo=timezone.utc), data={"notes": "أ"})
    with changes.recording("t1"):
        items.update(i, due=datetime(2027, 1, 9, tzinfo=timezone.utc), data={"notes": "أ", "repeat": "weekly"})
    items.update(i, text="دكتور الأسنان", data={"notes": "ب", "repeat": "weekly"})
    assert changes.undo(changes.of_turn("t1")) == 1
    row = items.get(i)
    assert row["text"] == "دكتور الأسنان" and row["due"].day == 5 and row["data"] == {"notes": "ب"}


def test_a_field_he_changed_again_is_not_taken_back_and_it_is_not_said_undone(his):
    i = items.add("shopping", "حليب")
    with changes.recording("t1"):
        items.update(i, text="لبن")
    items.update(i, text="لبنة")
    assert changes.undo(changes.of_turn("t1")) == 0 and items.get(i)["text"] == "لبنة"


def test_a_reminder_that_rang_since_does_not_ring_again(his):
    at = datetime.now(timezone.utc) + timedelta(hours=1)
    s = schedules.add("reminder", "الدوا", at)
    with changes.recording("t1"):
        schedules.update(s, text="دوا الضغط")
    schedules.update(s, status="sent")
    assert changes.undo(changes.of_turn("t1")) == 1
    assert schedules.get(s)["text"] == "الدوا" and schedules.get(s)["status"] == "sent"


def test_two_edits_of_one_turn_go_back_to_the_first(his):
    i = items.add("shopping", "حليب")
    with changes.recording("t1"):
        items.update(i, text="لبن")
        items.update(i, text="لبنة", priority="high")
    changes.undo(changes.of_turn("t1"))
    assert items.get(i)["text"] == "حليب" and not items.get(i)["priority"]


def test_a_turn_of_more_than_two_hundred_rows_comes_back_whole(his):
    for n in range(230):
        items.add("shopping", f"غرض {n}", done=True)
    with changes.recording("t1"):
        assert items.hide_done("shopping") == 230
    out = _run("undo", "t2")
    assert out["ok"] and out["undone"] == 230


def test_a_delete_that_cannot_be_kept_does_not_happen_quietly(his, monkeypatch):
    i = items.add("shopping", "حليب")

    def down(change, session=None):
        raise PyMongoError("blip")
    monkeypatch.setattr(changes, "keep", down)
    with pytest.raises(PyMongoError):          # in one transaction with the delete, so the delete goes too
        items.delete(i)


def test_a_task_put_back_tells_nothing_of_before(his):
    spec = {"instructions": "خبّريني", "tools": ["list_query"], "probe": {"tool": "list_query", "args": {}}}
    t = tasks.add("مراقبة", spec, every_minutes=60, first_at=datetime.now(timezone.utc) + timedelta(hours=1))
    for n in range(5):
        items.add("shopping", f"غرض {n}")
    tasks.remove(t)
    assert _run("undo")["ok"] and tasks.get(t)
    assert tasks.state(t)["made_seq"] == events.last_seq() > 5


def test_all_the_expenses_means_all_of_them_and_all_come_back(his):
    for n in range(75):
        entries.add("expense", f"م {n}", {"amount": 1})
    entries.add("note", "ملاحظة")
    asked = _run("log_delete", kind="expense", everything=True)
    assert asked["needs_confirmation"] and len(asked["ids"]) == 75 and "72" in asked["summary"]
    ctx = TurnCtx(user_id="userA", turn_id="t9", confirmed=True, held_ids=asked["ids"])
    with changes.recording("t9"):
        out = tools.execute("log_delete", {"kind": "expense", "everything": True}, ctx)
    assert out["ok"] and out["changed"] == 75 and entries.list_entries("expense") == []
    assert len(entries.list_entries("note")) == 1
    assert _run("undo")["undone"] == 75 and len(entries.list_entries("expense")) == 75


def test_a_very_long_log_says_what_is_left(his, monkeypatch):
    from app.brain import tools_blocks
    monkeypatch.setattr(tools_blocks, "DELETE_AT_ONCE", 6)
    for n in range(8):
        entries.add("expense", f"م {n}", {"amount": 1})
    asked = _run("log_delete", kind="expense", everything=True)
    assert "وبيضل" in asked["summary"] and len(asked["ids"]) == 6

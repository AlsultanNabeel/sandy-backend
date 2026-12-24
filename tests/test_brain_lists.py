"""Lists and reminders as the user means them: a habit ticked for today, a guess that
asks, «كمان حليب», moves and details, reminders only, a long list, totals, what rang,
and the weather where they live."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.blocks import entries, items, schedules
from app.brain import context, tools
from app.brain.ctx import TurnCtx
from app.utils import time as T
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def tenant(brain_db):  # noqa: F811
    T._cache.clear()
    with active_user_profile_context(A):
        yield brain_db
    T._cache.clear()


def _run(name, confirmed=False, **args):
    ctx = TurnCtx(user_id="userA")
    ctx.confirmed = confirmed
    return tools.execute(name, args, ctx)


def test_done_on_a_habit_ticks_today_and_keeps_the_habit(tenant):
    gym = items.add("habits", "الجيم")
    assert _run("list_update", id=gym, done=True)["ok"]
    assert not items.get(gym)["done"]
    kept = entries.list_entries("habit")
    assert len(kept) == 1 and kept[0]["data"]["habit_item_id"] == gym
    assert "أصلاً" in _run("list_update", id=gym, done=True)["reply"]
    assert len(entries.list_entries("habit")) == 1      # once a day


def test_a_near_spelling_is_not_acted_on(tenant):
    net = items.add("tasks", "دفع فاتورة النت")
    out = _run("list_update", match_text="دفع فاتورة المي", done=True)
    assert out["ok"] is False and "أقرب إشي «دفع فاتورة النت»" in out["reply"]
    assert not items.get(net)["done"]


def test_more_of_the_same_adds_to_its_quantity_and_a_new_time_moves_it(tenant):
    milk = items.add("shopping", "حليب")
    out = _run("list_add", list="shopping", text="حليب", qty=1)
    assert out["updated"] and items.get(milk)["data"]["qty"] == 2
    task = items.add("tasks", "التقرير")
    soon = (datetime.now() + timedelta(days=30)).replace(hour=10, minute=0, second=0, microsecond=0)
    _run("list_add", list="tasks", text="التقرير", due=soon.isoformat())
    assert items.get(task)["due"] is not None
    assert len(items.list_items("tasks")) == 1
    assert _run("list_add", list="tasks", text="التقرير")["already"]


def test_an_item_gets_its_priority_details_and_a_new_list(tenant):
    gym = items.add("habits", "الجيم")
    _run("list_update", id=gym, priority="high", data={"days": [1, 3], "time": "07:00"})
    row = items.get(gym)
    assert row["priority"] == "high" and row["data"] == {"days": [1, 3], "time": "07:00"}
    idea = items.add("tasks", "تطبيق للطبخ")
    _run("list_update", id=idea, move_to="plans")
    assert items.get(idea)["list"] == "plans"


def test_cancel_a_reminder_reaches_reminders_only_and_a_sealed_message_stays_sealed(tenant):
    later = datetime.now(timezone.utc) + timedelta(days=3)
    schedules.add("message_to_future_self", "سر بيني وبينك", later)
    schedules.add("scene", "light → off", later)
    out = _run("schedule_cancel", match_text="سر بيني وبينك")
    assert out["ok"] is False
    rows = _run("recall", query="")["rows"]
    texts = [r["text"] for r in rows]
    assert "سر بيني وبينك" not in texts and "light → off" not in texts
    assert "(رسالة مختومة لحد موعدها)" in texts


def test_a_long_list_still_shows_the_newest_and_the_soonest(tenant):
    old = datetime.now(timezone.utc) - timedelta(days=10)
    for n in range(60):
        items.add("tasks", f"مهمة قديمة {n}", created_at=old + timedelta(minutes=n))
    soon = items.add("tasks", "موعد قريب", due=datetime.now(timezone.utc) + timedelta(hours=2),
                     created_at=old - timedelta(days=1))
    newest = items.add("tasks", "أحدث مهمة")
    block = context.state_block()
    assert f"#{soon}" in block and f"#{newest}" in block


def test_spending_comes_back_summed(tenant):
    for n in range(40):
        entries.add("expense", f"قهوة {n}", {"amount": 5, "category": "food"})
    entries.add("expense", "مواصلات", {"amount": 20, "category": "transport"})
    out = _run("recall", kind="expense")
    assert out["spending"]["total"] == 220 and out["spending"]["count"] == 41
    assert out["spending"]["by_category"] == {"food": 200, "transport": 20}


def test_reminders_that_rang_are_found(tenant):
    now = datetime.now(timezone.utc)
    sid = schedules.add("reminder", "الدوا", now + timedelta(minutes=1))
    schedules.update(sid, status="sent")
    tenant["sandy_schedules"].update_one({"_id": sid}, {"$set": {"fired_at": now - timedelta(hours=3)}})
    schedules.add("reminder", "بكرا", now + timedelta(days=1))
    out = _run("recall", rang=True)
    assert [r["text"] for r in out["rows"]] == ["الدوا"] and out["rows"][0]["rang_at"]


def test_weather_with_no_city_is_where_they_live(tenant, monkeypatch):
    from app.features import weather

    asked = []
    monkeypatch.setattr(weather, "get_weather", lambda city: asked.append(city) or {"x": 1})
    monkeypatch.setattr(weather, "format_weather_for_prompt", lambda d, day: "مشمس")
    tenant["sandy_users"].insert_one({"_id": "userA", "city": "Ramallah"})
    assert _run("weather")["ok"] and asked == ["Ramallah"]
    # No saved city: no guessed or default one (it was Egypt's for everyone); she asks.
    tenant["sandy_users"].update_one({"_id": "userA"}, {"$unset": {"city": ""}})
    T.note_zone("userA", "Asia/Amman")
    out = _run("weather")
    assert not out["ok"] and "مدينة" in out["reply"]
    assert asked == ["Ramallah"]


def test_a_city_is_looked_up_as_itself_not_in_egypt(monkeypatch):
    from app.features import weather

    urls = []
    monkeypatch.setattr(weather, "_fetch_weather", lambda url: urls.append(url) or {})
    weather._cache.clear()
    weather.get_weather("Amman")
    assert urls and "Egypt" not in urls[0] and "Amman" in urls[0]


def test_an_alarm_reminder_is_marked_and_can_be_unmarked(tenant):
    out = _run("schedule", kind="reminder", text="صحّيني", in_minutes=60, important=True)
    assert "منبه" in out["reply"]
    assert schedules.get(out["id"])["payload"] == {"important": True}      # keeps to a Focus
    loud = _run("schedule", kind="reminder", text="الطيارة", in_minutes=90, important=True, break_focus=True)
    assert schedules.get(loud["id"])["payload"] == {"important": True, "break_focus": True}
    assert "منبه" in context.state_block()
    _run("schedule_update", id=out["id"], important=False, confirmed=True)
    assert schedules.get(out["id"])["payload"]["important"] is False


def _bought_last_week(db, item_id):
    items.update(item_id, done=True)
    db["sandy_items"].update_one({"_id": item_id}, {"$set": {
        "done_at": datetime.now(timezone.utc) - timedelta(days=7)}})


def _turn(turn, name, language="ar", **args):
    from app.blocks import changes
    from app.brain import lang
    ctx = TurnCtx(user_id="userA", turn_id=turn)
    with changes.recording(turn), lang.using(language):
        return tools.execute(name, args, ctx), ctx


@pytest.mark.parametrize("named", [{}, {"match_text": "خبز"}])
@pytest.mark.parametrize("order", ["tick_first", "expense_first"])
def test_an_expense_taken_back_reopens_the_very_item_it_ticked(tenant, named, order):
    """Two «خبز» on the list, the second bought: undoing that purchase, named or not, takes
    the expense and that very tick back, and a «reopen the bread» beside it never asks which
    nor reopens the other."""
    first, second = items.add("shopping", "خبز"), items.add("shopping", "خبز")
    _bought_last_week(tenant, first)
    steps = [("list_update", {"id": second, "done": True}),
             ("remember", {"kind": "expense", "text": "خبز", "data": {"amount": 5}})]
    for name, args in (steps if order == "tick_first" else steps[::-1]):
        assert _turn("buy", name, **args)[0]["ok"]
    assert entries.list_entries("expense")[0]["data"]["item_ids"] == [second]
    out, ctx = _turn("back", "undo", **named)
    assert out["ok"], out
    assert entries.list_entries("expense") == []
    assert not items.get(second)["done"] and items.get(first)["done"]
    again = tools.execute("list_update", {"match_text": "خبز", "done": False}, ctx)
    assert again["ok"] and not again.get("needs_choice"), again
    assert items.get(first)["done"]


@pytest.mark.parametrize("language, back", [("ar", "ورجّعت «خبز» عالقائمة"),
                                            ("en", "«خبز» is back on the list")])
def test_deleting_the_expense_reopens_its_item_and_a_reopen_first_picks_it(tenant, language, back):
    first, second = items.add("shopping", "خبز"), items.add("shopping", "خبز")
    _bought_last_week(tenant, first)
    _turn("buy", "list_update", id=second, done=True)
    _turn("buy", "remember", kind="expense", text="خبز", data={"amount": 5})
    # The reopen named before the delete in the same reply: the bought one, never asked.
    out, _ = _turn("back", "list_update", match_text="خبز", done=False)
    assert out["ok"] and not items.get(second)["done"] and items.get(first)["done"], out
    items.update(second, done=True)
    gone, _ = _turn("back2", "log_delete", language, kind="expense", match_text="خبز")
    assert gone["ok"] and back in gone["reply"], gone
    assert not items.get(second)["done"] and items.get(first)["done"]


def test_an_expense_for_something_else_links_nothing(tenant):
    bread = items.add("shopping", "خبز")
    _turn("buy", "list_update", id=bread, done=True)
    _turn("buy", "remember", kind="expense", text="فاتورة الكهربا", data={"amount": 50})
    assert "item_ids" not in (entries.list_entries("expense")[0].get("data") or {})
    assert _turn("x", "remember", kind="expense", text="خبز",
                 data={"amount": 1, "item_ids": ["forged"]})[0]["ok"]
    # By its text, not by place: two expenses saved in one millisecond come back in either order.
    [bought] = [e for e in entries.list_entries("expense") if e.get("text") == "خبز"]
    assert bought["data"]["item_ids"] == [bread]


def test_a_purchase_never_links_another_accounts_item(tenant):
    from brain_fakes import B
    bread = items.add("shopping", "خبز")
    _turn("buy", "list_update", id=bread, done=True)
    with active_user_profile_context(B):
        _turn("b", "remember", kind="expense", text="خبز", data={"amount": 5})
        assert "item_ids" not in (entries.list_entries("expense")[0].get("data") or {})



def test_a_purchase_linked_while_the_category_lands_keeps_both(tenant, monkeypatch):
    """The tick that links an expense to its item wrote back the whole row it read, so a
    category that landed in between was lost."""
    from app.brain import tools_blocks
    eid = entries.add("expense", "خبز", {"amount": 5}, embed=False)
    bread = items.add("shopping", "خبز")
    alike = tools_blocks._alike

    def category_lands(a, b):
        entries.update(eid, data={"category": "food"}, embed=False, merge=True)
        return alike(a, b)
    monkeypatch.setattr(tools_blocks, "_alike", category_lands)
    assert _turn("buy", "list_update", id=bread, done=True)[0]["ok"]
    assert entries.get(eid)["data"] == {"amount": 5, "category": "food", "item_ids": [bread]}

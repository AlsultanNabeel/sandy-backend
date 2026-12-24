"""A repeating task moves one step for one «done», however many times it is sent, is kept as done
that day, and keeps its own day of the month."""
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from test_blocks_api import _h, c  # noqa: F401

from app.blocks import _base, events, items
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context



def _make(c, due, repeat):  # noqa: F811
    return c.post("/api/items", json={"list": "tasks", "text": "اسقي الزرع", "due": due.isoformat(),
                                      "data": {"repeat": repeat}}, headers=_h()).get_json()["id"]


def test_the_same_tick_sent_twice_moves_it_once(c):  # noqa: F811
    iid = _make(c, datetime.now(USER_TZ) + timedelta(hours=2), "daily")
    first = c.patch(f"/api/items/{iid}", json={"done": True, "tick": "a" * 32}, headers=_h()).get_json()["item"]
    again = c.patch(f"/api/items/{iid}", json={"done": True, "tick": "a" * 32}, headers=_h()).get_json()["item"]
    assert again["due"] == first["due"] and "ticks" not in again
    # Another tap is another day.
    other = c.patch(f"/api/items/{iid}", json={"done": True, "tick": "b" * 32}, headers=_h()).get_json()["item"]
    assert datetime.fromisoformat(other["due"]) - datetime.fromisoformat(first["due"]) >= timedelta(hours=23)


@pytest.fixture
def his(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        yield brain_db


def test_it_is_kept_as_done_today_and_open_still(his):
    i = items.add("tasks", "الزرع", due=datetime.now(timezone.utc) + timedelta(hours=1), data={"repeat": "daily"})
    items.update(i, done=True, tick="t1")
    row = items.get(i)
    assert row["done"] is False and row["done_at"] and "month_day" not in row
    assert [e["op"] for e in _base.coll(events.EVENTS).find().sort("seq", 1)] == ["added", "done"]
    now = datetime.now(timezone.utc)
    assert [r["id"] for r in items.touched_between(now - timedelta(minutes=1), now + timedelta(minutes=1))] == [i]


def test_the_31st_stays_the_31st_after_a_short_month(his, monkeypatch):
    clock = [datetime(2027, 1, 30, 12, tzinfo=timezone.utc)]
    monkeypatch.setattr(items._base, "now", lambda: clock[0])
    i = items.add("tasks", "الإيجار", due=datetime(2027, 1, 31, 9, tzinfo=USER_TZ), data={"repeat": "monthly"})
    seen = []
    for n in range(4):
        items.update(i, done=True, tick=f"t{n}")
        due = items.get(i)["due"]
        due = (due if due.tzinfo else due.replace(tzinfo=timezone.utc)).astimezone(USER_TZ)
        seen.append((due.month, due.day))
        clock[0] = due.astimezone(timezone.utc) - timedelta(hours=1)
    assert seen == [(2, 28), (3, 31), (4, 30), (5, 31)]
    # His own new date is the day from then on.
    items.update(i, due=datetime(2027, 6, 15, 9, tzinfo=USER_TZ))
    clock[0] = datetime(2027, 6, 15, 5, tzinfo=timezone.utc)
    items.update(i, done=True, tick="t9")
    assert items.get(i)["due"].month == 7 and items.get(i)["due"].day == 15

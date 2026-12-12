"""The call's day brief reads its pieces side by side: read one after another they held the call
two seconds before Gemini was dialled (12 Dec 2026, `call context: ... brief=2270`). Each read
still runs in his own account."""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest

from app import notify
from app.blocks import items, schedules
from app.features import day_brief, jobs, suggestions_store, users_store
from app.utils.user_profiles import active_user_profile_context, current_user_id

WAIT = 0.2


def _slow(make):
    def read(*_a, **_k):
        time.sleep(WAIT)
        return make()
    return read


@pytest.fixture
def slow_db(monkeypatch):
    """Every read the brief makes takes a round trip, and answers with the account it ran in."""
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(day_brief, "offered", lambda uid: True)
    monkeypatch.setattr(users_store, "brief_told", _slow(dict))

    def reminders(kind, status, **_k):
        if status == "pending":
            return [{"fire_at": now + timedelta(minutes=5), "text": f"موعد {current_user_id()}"}]
        return [{"fire_at": now - timedelta(hours=1), "text": f"فشل {current_user_id()}"}]

    def listed(**k):
        if "due_after" in k:
            return [{"due": now + timedelta(hours=1), "text": f"مهمة {current_user_id()}"}]
        return [{"due": now - timedelta(days=1), "text": f"متأخر {current_user_id()}"}]

    def slow_kw(fn):
        def read(*a, **k):
            time.sleep(WAIT)
            return fn(*a, **k)
        return read

    monkeypatch.setattr(schedules, "list_schedules", slow_kw(reminders))
    monkeypatch.setattr(items, "list_items", slow_kw(listed))
    monkeypatch.setattr(notify, "unseen", _slow(lambda: [{"id": "n1", "title": "سعر",
                                                          "body": f"نزل {current_user_id()}"}]))
    monkeypatch.setattr(jobs, "offered", lambda uid: True)
    monkeypatch.setattr(jobs, "unseen", _slow(lambda: [{"id": "j1", "title": "شغل",
                                                        "result": f"خلص {current_user_id()}"}]))
    monkeypatch.setattr(suggestions_store, "offered_to", lambda uid: True)
    monkeypatch.setattr(suggestions_store, "ready", _slow(lambda: [{"id": "s1"}]))
    monkeypatch.setattr(suggestions_store, "may_offer", _slow(lambda: True))


def test_the_calls_brief_reads_side_by_side(slow_db):
    with active_user_profile_context({"chat_id": "userA"}):
        t = time.monotonic()
        brief = day_brief.call_brief("userA")
        took = time.monotonic() - t
    # Nine reads of 0.2 s one after another took 1.8 s; side by side, two rounds.
    assert took < 4 * WAIT, f"the brief took {took:.2f} s: its reads still run one after another"
    assert [r["text"] for r in brief["today"]] == ["موعد userA", "مهمة userA"]
    assert [r["kind"] for r in brief["changed"]] == ["result", "job"]
    assert [r["text"] for r in brief["forgotten"]] == ["متأخر userA", "فشل userA"]
    assert brief["suggestion"] == {"id": "s1"} and brief["again"] is False


def test_each_accounts_reads_stay_its_own(slow_db):
    def brief_of(uid):
        with active_user_profile_context({"chat_id": uid}):
            return day_brief.call_brief(uid)

    with ThreadPoolExecutor(2) as pool:
        a, b = pool.map(brief_of, ["userA", "userB"])
    block_a, block_b = day_brief.call_block(a), day_brief.call_block(b)
    assert "userA" in block_a and "userB" not in block_a
    assert "userB" in block_b and "userA" not in block_b

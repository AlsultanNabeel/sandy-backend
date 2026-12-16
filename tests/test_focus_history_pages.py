"""The app's past-focus-sessions page reads all of them a page at a time and can search
(`focus_store.focus_history` with `before` and `q`, `GET /api/life/focus/history`).

Until 16 Dec 2026 the history route gave only the newest 200 sessions, so older ones could never
be shown, and nothing could be found by what it was on.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.features import focus_store
from app.utils.user_profiles import active_user_profile_context

T0 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


def _session(db, user_id, n, label=""):
    at = T0 + timedelta(hours=n)
    db["sandy_focus"].insert_one({
        "_id": uuid.uuid4().hex, "user_id": user_id, "label": label, "state": "done",
        "focus_min": 25, "cycles": 1, "started_at": at, "ended_at": at + timedelta(minutes=25),
        "focused_min": 25})


def _history(user=A, **kw):
    with active_user_profile_context(user):
        return focus_store.focus_history(**kw)


def test_before_gives_the_next_older_page_and_the_pages_meet(brain_db):  # noqa: F811
    for n in range(5):
        _session(brain_db, "userA", n, f"جلسة {n}")
    first = _history(limit=2)
    assert [r["label"] for r in first] == ["جلسة 4", "جلسة 3"]
    second = _history(limit=2, before=first[-1]["started_at"])
    assert [r["label"] for r in second] == ["جلسة 2", "جلسة 1"]
    last = _history(limit=2, before=second[-1]["started_at"])
    assert [r["label"] for r in last] == ["جلسة 0"]
    assert _history(limit=2, before=last[-1]["started_at"]) == []


def test_an_unreadable_before_is_ignored(brain_db):  # noqa: F811
    _session(brain_db, "userA", 0, "قراية")
    assert [r["label"] for r in _history(before="مبارح")] == ["قراية"]


def test_search_keeps_the_labels_that_hold_it_case_ignored(brain_db):  # noqa: F811
    _session(brain_db, "userA", 0, "Physics exam")
    _session(brain_db, "userA", 1, "الفيزيا")
    _session(brain_db, "userA", 2, "التقرير")
    assert [r["label"] for r in _history(q="physics")] == ["Physics exam"]
    assert [r["label"] for r in _history(q="فيزيا")] == ["الفيزيا"]
    # A search is words, never a pattern.
    assert _history(q=".*") == []


def test_another_accounts_sessions_never_show(brain_db):  # noqa: F811
    _session(brain_db, "userB", 0, "الفيزيا")
    assert _history(q="الفيزيا") == []
    assert [r["label"] for r in _history(B, q="الفيزيا")] == ["الفيزيا"]


def test_the_route_passes_before_and_q(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    for n in range(3):
        _session(brain_db, "userA", n, "الفيزيا" if n != 1 else "التقرير")
    c = create_app(mongo_db=brain_db).test_client()
    h = {"Authorization": f"Bearer {make_token('user', user_id='userA')}"}
    rows = c.get("/api/life/focus/history?limit=1", headers=h).get_json()["sessions"]
    assert len(rows) == 1
    older = c.get("/api/life/focus/history", headers=h,
                  query_string={"before": rows[0]["started_at"], "q": "فيزيا"}).get_json()["sessions"]
    assert [r["label"] for r in older] == ["الفيزيا"] and older[0]["started_at"] < rows[0]["started_at"]

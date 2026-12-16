"""How much he focused, from talk (`focus` with `history`, `focus_store.focus_between`).

Until 16 Dec 2026 only the app's week line knew: she could not answer «قديش ركّزت هالأسبوع؟».
A session under a minute counts nowhere (as on the app), and another account's never.
"""
from __future__ import annotations

import uuid
from datetime import timedelta

from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.brain import tools
from app.brain.ctx import TurnCtx
from app.brain.when import period_range
from app.utils.user_profiles import active_user_profile_context


def _run(user, **args):
    with active_user_profile_context(user):
        return tools.execute("focus", args, TurnCtx(user_id=user["chat_id"], message="x"))


def _session(db, user_id, at, minutes, label="", state="done"):
    db["sandy_focus"].insert_one({
        "_id": uuid.uuid4().hex, "user_id": user_id, "label": label, "state": state,
        "focus_min": 25, "cycles": 1, "started_at": at, "ended_at": at + timedelta(minutes=minutes),
        "focused_min": minutes})


def _in_this_week():
    start, end = period_range("week")
    return min(start + timedelta(hours=1), end - timedelta(minutes=5))


def test_the_week_adds_his_sessions_and_names_the_newest(brain_db):  # noqa: F811
    at = _in_this_week()
    _session(brain_db, "userA", at, 25, "الفيزيا")
    _session(brain_db, "userA", at + timedelta(minutes=1), 15, "التقرير", state="cancelled")
    r = _run(A, action="history", period="week")
    assert r["ok"] and r["minutes"] == 40 and r["sessions"] == 2
    assert r["newest"][0]["label"] == "التقرير" and r["newest"][0]["finished"] is False
    assert r["newest"][1]["finished"] is True


def test_no_period_is_this_week_and_a_wrong_one_too(brain_db):  # noqa: F811
    _session(brain_db, "userA", _in_this_week(), 30)
    assert _run(A, action="history")["period"] == "week"
    assert _run(A, action="history", period="decade")["minutes"] == 30


def test_a_session_outside_the_period_or_under_a_minute_counts_nowhere(brain_db):  # noqa: F811
    start, _ = period_range("week")
    _session(brain_db, "userA", start - timedelta(days=1), 50)
    _session(brain_db, "userA", _in_this_week(), 0)
    r = _run(A, action="history", period="week")
    assert r["minutes"] == 0 and r["sessions"] == 0 and r["newest"] == []
    assert _run(A, action="history", period="last_week")["minutes"] == 50


def test_a_running_session_is_not_in_the_history(brain_db):  # noqa: F811
    _run(A, action="start", minutes=25)
    assert _run(A, action="history", period="today")["sessions"] == 0


def test_another_accounts_sessions_never_count(brain_db):  # noqa: F811
    _session(brain_db, "userB", _in_this_week(), 90)
    assert _run(A, action="history")["minutes"] == 0
    assert _run(B, action="history")["minutes"] == 90


def test_the_newest_named_are_capped_but_all_are_counted(brain_db):  # noqa: F811
    at = _in_this_week()
    for i in range(8):
        _session(brain_db, "userA", at + timedelta(seconds=i), 10)
    r = _run(A, action="history")
    assert r["sessions"] == 8 and r["minutes"] == 80 and len(r["newest"]) == 5


"""One account's slow push, robot or task keeps no other account's reminder waiting."""
from __future__ import annotations

import threading
import time
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import brain_db  # noqa: F401

from app.services import schedule_runner as R
from app.services.crew import Crew


def _row(db, uid, kind="reminder", **kw):
    row = {"_id": f"{uid}-{kind}-{len(list(db['sandy_schedules'].find()))}", "user_id": uid, "kind": kind,
           "text": uid, "status": "pending", "payload": {},
           "fire_at": datetime.now(timezone.utc) - timedelta(seconds=5), **kw}
    db["sandy_schedules"].insert_one(row)
    return row["_id"]


@pytest.fixture
def slow(monkeypatch):
    """(what fired, the gate one account's work waits at)."""
    gate, fired = threading.Event(), []

    def fire(doc, uid, _now):
        if uid == "slow":
            gate.wait(10)
        fired.append(uid)
        return True, ""
    monkeypatch.setattr(R, "_fire", fire)
    monkeypatch.setattr(R, "CREWS", {R.REMINDER_ONLY: Crew("reminders", 2, 0.5), R.TASK_ONLY: Crew("tasks", 2, 0.5)})
    yield fired, gate
    gate.set()
    for crew in R.CREWS.values():
        crew.stop()


@pytest.mark.parametrize("kind, tick", [("reminder", R.run_due_reminders), ("task", R.run_due_tasks)])
def test_the_others_fire_while_one_is_slow_and_he_fires_once(brain_db, slow, kind, tick):  # noqa: F811
    fired, gate = slow
    _row(brain_db, "slow", kind)
    _row(brain_db, "other", kind)
    began = time.monotonic()
    assert tick(brain_db) == 1 and fired == ["other"]
    _row(brain_db, "other", kind)              # due while the slow one is still at it
    assert tick(brain_db) == 1 and fired == ["other", "other"]
    assert time.monotonic() - began < 5
    gate.set()
    for _ in range(100):
        if "slow" in fired:
            break
        time.sleep(0.02)
    time.sleep(0.1)
    tick(brain_db)
    assert fired.count("slow") == 1


def test_work_no_one_takes_up_shows_in_health(monkeypatch):
    from app.utils import process_leader
    monkeypatch.setitem(process_leader._held, "schedulers", object())
    monkeypatch.setattr(R, "_started", True)
    monkeypatch.setattr(R, "_ticked", dict.fromkeys(R.STALE_AFTER_S, time.monotonic()))
    gate, crew = threading.Event(), Crew("reminders", 1, 0.05)
    monkeypatch.setattr(R, "CREWS", {R.REMINDER_ONLY: crew})
    crew.round(["a", "b"], lambda _uid: gate.wait(10) and 1)
    assert R.health()["ok"] is True
    monkeypatch.setitem(R.STALE_AFTER_S, "reminders", -1)
    monkeypatch.setattr(crew, "longest_wait_s", lambda: 500.0)
    monkeypatch.setitem(R.STALE_AFTER_S, "reminders", 120)
    assert R.health()["ok"] is False and R.health()["age_s"]["reminders"] == 500
    gate.set()
    crew.stop()


def test_a_crew_counts_what_waits_and_starts_again_after_a_stop():
    gate, crew = threading.Event(), Crew("x", 1, 0.05)
    crew.round(["a", "b"], lambda _uid: gate.wait(10) and 1)
    time.sleep(0.1)
    assert crew.longest_wait_s() >= 0.1
    crew.stop()
    assert crew.longest_wait_s() == 0
    gate.set()
    assert Crew("y", 1, 5).round(["a", "b"], lambda _uid: 1) == 2
    assert crew.round(["c"], lambda _uid: 1) == 1


def test_an_account_that_fails_stops_no_other():
    def work(uid):
        if uid == "bad":
            raise RuntimeError("x")
        return 1
    assert Crew("x", 2, 5).round(["bad", "good"], work) == 1


def test_a_long_round_holds_its_last_row_as_long_as_its_first(brain_db, monkeypatch):  # noqa: F811
    """The rows before it took minutes: its claim is counted from when it is taken, or the next
    tick would take it as let go and ring it again."""
    _row(brain_db, "u"), _row(brain_db, "u")
    clock, left = [1000.0], []

    def fire(_doc, _uid, now):
        held = brain_db["sandy_schedules"].find({"claimed_until": {"$ne": None}})
        until = max(r["claimed_until"].replace(tzinfo=timezone.utc) for r in held if r.get("claimed_until"))
        left.append(until - now - timedelta(seconds=clock[0] - 1000))
        clock[0] += 400
        return True, ""
    monkeypatch.setattr(R, "_fire", fire)
    monkeypatch.setattr(R.time, "monotonic", lambda: clock[0])
    from app.utils.user_profiles import active_user_profile_context, as_user
    with active_user_profile_context(as_user("u")):
        R.run_due("u", kinds=R.REMINDER_ONLY)
    assert len(left) == 2 and all(x > R.CLAIM_LEASE - timedelta(seconds=2) for x in left)


def test_a_slow_mail_holds_no_scene_and_a_step_that_fails_keeps_no_other(brain_db, monkeypatch):  # noqa: F811
    _row(brain_db, "u", "reminder")
    monkeypatch.setattr(R, "_fire", lambda *_a: (True, ""))
    monkeypatch.setattr(R, "_flush_held", lambda _db: pytest.fail("the minute's rows waited on the mail"))
    assert R.run_all_due(brain_db) == 1
    went = []

    def broken(_db):
        raise KeyError("x")
    for name in ("_scan_routines", "_finish_listening", "_sweep_jobs", "_idle_life", "_night_updates"):
        monkeypatch.setattr(R, name, lambda _db, name=name: went.append(name))
    monkeypatch.setattr(R, "_flush_held", broken)
    R.run_upkeep(brain_db)
    assert len(went) == 5


def test_a_slow_or_broken_focus_bell_keeps_no_other_waiting(brain_db, monkeypatch):  # noqa: F811
    from app.features import focus_store
    gate, rang = threading.Event(), []

    def advance(uid):
        if uid == "broken":
            raise TypeError("x")
        if uid == "slow":
            gate.wait(10)
        rang.append(uid)
    monkeypatch.setattr(focus_store, "users_with_phase_over", lambda _db: ["broken", "slow", "z"])
    monkeypatch.setattr(focus_store, "advance", advance)
    monkeypatch.setattr(R, "CREWS", {R.QUICK: Crew("schedules", 2, 0.5), R.FOCUS: Crew("focus", 2, 0.5)})
    R.run_all_due(brain_db)
    assert rang == ["z"]
    gate.set()
    for crew in R.CREWS.values():
        crew.stop()

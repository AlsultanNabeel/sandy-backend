"""A slow task holds nothing else of the minute (B6-04)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.services import schedule_runner
from brain_fakes import brain_db  # noqa: F401


def test_the_minutes_work_does_not_run_a_task_and_the_tasks_job_does(brain_db, monkeypatch):  # noqa: F811
    due = datetime.now(timezone.utc) - timedelta(seconds=5)
    brain_db["sandy_schedules"].insert_many([
        {"_id": k, "user_id": "userA", "kind": k, "text": k, "status": "pending",
         "fire_at": due, "payload": {}} for k in ("task", "reminder")])
    fired = []
    monkeypatch.setattr(schedule_runner, "_fire", lambda doc, uid, now: (fired.append(doc["kind"]) or True, ""))
    schedule_runner.run_all_due(brain_db)
    assert fired == ["reminder"]
    schedule_runner.run_due_tasks(brain_db)
    assert fired == ["reminder", "task"]


def test_the_tasks_have_a_job_of_their_own(monkeypatch, brain_db):  # noqa: F811
    from apscheduler.schedulers.background import BackgroundScheduler
    jobs = {}
    monkeypatch.setattr(BackgroundScheduler, "add_job", lambda self, fn, *a, **k: jobs.update({k["id"]: (fn, k)}))
    monkeypatch.setattr(BackgroundScheduler, "start", lambda self: None)
    monkeypatch.setattr(schedule_runner, "_started", False)
    monkeypatch.setattr(schedule_runner, "_scheduler", None)
    monkeypatch.setattr(schedule_runner, "_ticked", {})
    monkeypatch.setattr("app.utils.process_leader.claim_leadership", lambda name: True)
    assert schedule_runner.start_schedule_runner(brain_db)
    assert jobs["tasks"][0] is schedule_runner.run_due_tasks and jobs["tasks"][1]["max_instances"] == 1

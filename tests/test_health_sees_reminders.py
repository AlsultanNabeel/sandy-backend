"""`/health` says no when the server answers but rings nothing: the schedule runner never started,
or its ticks stopped."""
from __future__ import annotations

import pytest

from app.api.server import create_app
from app.services import schedule_runner
from app.utils import process_leader


class _Db:
    name = "test"

    def command(self, what):
        return {"ok": 1}


@pytest.fixture
def health(monkeypatch):
    monkeypatch.setitem(process_leader._held, "schedulers", object())
    monkeypatch.setattr(schedule_runner, "_started", True)
    monkeypatch.setattr(schedule_runner, "_ticked", {})
    clock = [10_000.0]
    monkeypatch.setattr(schedule_runner.time, "monotonic", lambda: clock[0])
    client = create_app(mongo_db=_Db()).test_client()

    def ask(later=0):
        clock[0] += later
        answer = client.get("/health")
        return answer.status_code, answer.get_json()
    return ask


def _tick(monkeypatch):
    monkeypatch.setattr(schedule_runner, "_fire_tenants", lambda *a: 0)
    for name in ("_flush_held", "_scan_routines", "_finish_listening", "_move_focus", "_idle_life"):
        monkeypatch.setattr(schedule_runner, name, lambda db: None)
    monkeypatch.setattr(schedule_runner, "_sweep_jobs", lambda db: None)
    schedule_runner.run_due_reminders(None)
    schedule_runner.run_due_tasks(None)
    schedule_runner.run_all_due(None)


def test_ticking_reminders_are_well_and_stopped_ones_are_not(health, monkeypatch):
    _tick(monkeypatch)
    assert health()[0] == 200
    assert health(later=60)[0] == 200
    code, body = health(later=120)
    assert code == 503 and body["ok"] is False and body["mongo"]["ok"] and body["schedules"]["age_s"]["reminders"] == 180


def test_a_tick_that_raises_every_time_is_not_well(health, monkeypatch):
    _tick(monkeypatch)

    def broken(*args):
        raise RuntimeError("x")
    monkeypatch.setattr(schedule_runner, "_fire_tenants", broken)
    with pytest.raises(RuntimeError):
        schedule_runner.run_due_reminders(None)
    assert health(later=130)[0] == 503


def test_a_runner_that_never_started_is_not_well(health, monkeypatch):
    monkeypatch.setattr(schedule_runner, "_started", False)
    assert health()[0] == 503


def test_another_workers_schedules_are_not_this_ones_to_judge(health, monkeypatch):
    monkeypatch.delitem(process_leader._held, "schedulers")
    code, body = health()
    assert code == 200 and "schedules" not in body

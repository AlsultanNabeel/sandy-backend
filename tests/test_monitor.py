"""The monitor (`features/monitor.py`): the few watched checks, the robots not heard lately, and
the one report, which carries states and counts and no account or words."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import mongomock
import pytest

from app.features import monitor

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def db(monkeypatch):
    db = mongomock.MongoClient().db
    monkeypatch.setattr(monitor, "get_db", lambda: db)
    monkeypatch.setattr(monitor, "_in_row", {})
    from app.services import schedule_runner
    monkeypatch.setattr(schedule_runner, "health", lambda: {})
    return db


def test_a_few_fails_in_a_row_fail_and_one_success_clears(db):
    for _ in range(monitor.FAILS_IN_ROW - 1):
        monitor.note("voice", False)
    assert not monitor.failing(db, NOW)["voice"]
    monitor.note("voice", False)
    assert monitor.failing(db, NOW)["voice"]
    monitor.note("voice", True)
    assert not monitor.failing(db, NOW)["voice"]


def test_the_chat_models_open_breaker_fails(db, monkeypatch):
    from app.utils import circuit_breaker
    monkeypatch.setattr(circuit_breaker, "states", lambda: {monitor.MODEL_BREAKER: "OPEN"})
    assert monitor.failing(db, NOW)["model"]
    # A probe still out is not solved: only a call that went through closes it.
    monkeypatch.setattr(circuit_breaker, "states", lambda: {monitor.MODEL_BREAKER: "HALF_OPEN"})
    assert monitor.failing(db, NOW)["model"]
    monkeypatch.setattr(circuit_breaker, "states", lambda: {monitor.MODEL_BREAKER: "CLOSED"})
    assert not monitor.failing(db, NOW)["model"]


def test_every_breaker_is_listed_by_its_name():
    from app.utils import circuit_breaker
    import app.integrations.openai_client  # noqa: F401 — makes its breakers
    names = circuit_breaker.states()
    assert names[monitor.MODEL_BREAKER] in ("CLOSED", "OPEN", "HALF_OPEN")
    assert "openai-fallback" in names


def test_stale_ticks_fail_the_jobs(db, monkeypatch):
    from app.services import schedule_runner
    monkeypatch.setattr(schedule_runner, "health", lambda: {"ok": False, "age_s": {}})
    assert monitor.failing(db, NOW)["jobs"]
    monkeypatch.setattr(schedule_runner, "health", lambda: {"ok": True, "age_s": {}})
    assert not monitor.failing(db, NOW)["jobs"]


def test_the_backup_fails_once_its_mark_is_old_and_never_before_the_first(db):
    assert not monitor.failing(db, NOW)["backup"]
    db[monitor.COLL].insert_one({"_id": "backup", "kind": "mark", "at": NOW - timedelta(hours=20)})
    assert not monitor.failing(db, NOW)["backup"]
    db[monitor.COLL].update_one({"_id": "backup"}, {"$set": {"at": NOW - timedelta(hours=27)}})
    assert monitor.failing(db, NOW)["backup"]


def test_a_robot_gone_ten_minutes_is_gone_and_one_gone_for_days_is_old_news(db):
    nodes = db["sandy_nodes"]
    nodes.insert_many([
        {"node_id": "n-now", "user_id": "u1", "last_seen": NOW - timedelta(seconds=20)},
        {"node_id": "n-gone", "user_id": "u2", "last_seen": NOW - timedelta(minutes=11)},
        {"node_id": "n-old", "user_id": "u3", "last_seen": NOW - timedelta(days=3)},
        {"node_id": "n-free", "user_id": "", "last_seen": NOW - timedelta(minutes=11)},
    ])
    assert monitor.robots_gone(db, NOW) == [{"node_id": "n-gone", "user_id": "u2"}]


def test_no_steel_key_is_not_the_browser_failing(db, monkeypatch):
    from app.integrations import steel_client
    monkeypatch.setattr(steel_client.config, "STEEL_API_KEY", "")
    with pytest.raises(steel_client.SteelError):
        steel_client.create_session()
    assert monitor.fails_in_row("browser") == 0
    monkeypatch.setattr(steel_client.config, "STEEL_API_KEY", "k")
    monkeypatch.setattr(steel_client, "_post", lambda *a, **k: {})
    with pytest.raises(steel_client.SteelError):
        steel_client.create_session()
    assert monitor.fails_in_row("browser") == 1
    monkeypatch.setattr(steel_client, "_post", lambda *a, **k: {"id": "s1"})
    steel_client.create_session()
    assert monitor.fails_in_row("browser") == 0

    def busy(*a, **k):   # Steel's own limit of sessions: it is up, and said no to this one
        raise steel_client.SteelError("Steel answered 429", 429)
    monkeypatch.setattr(steel_client, "_post", busy)
    for _ in range(monitor.FAILS_IN_ROW):
        with pytest.raises(steel_client.SteelError):
            steel_client.create_session()
    assert monitor.fails_in_row("browser") == 0


def test_the_report_has_counts_and_no_account(db):
    db["sandy_nodes"].insert_one({"node_id": "n-gone", "user_id": "u-private",
                                  "last_seen": NOW - timedelta(minutes=30)})
    db["sandy_robot_events"].insert_one({"user_id": "u-private", "kind": "crash",
                                         "detail": "private words", "at": NOW})
    out = monitor.report(db, NOW)
    assert out["database"] is True
    assert out["robots_gone"] == 1 and out["robot_crashes_24h"] == 1
    assert set(out["failing"]) == set(monitor.WATCHED) - {"robot", "database"}
    text = repr(out)
    assert "u-private" not in text and "n-gone" not in text and "private words" not in text


@pytest.fixture()
def client(monkeypatch, db):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app import config
    from app.api.server import create_app
    monkeypatch.setattr(config, "SANDY_OWNER_ACCOUNTS", "owner1")
    return create_app(mongo_db=db).test_client()


def _h(uid):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def test_only_the_owner_reads_the_report(client):
    assert client.get("/api/owner/monitor").status_code == 401
    assert client.get("/api/owner/monitor", headers=_h("u2")).status_code == 404
    got = client.get("/api/owner/monitor", headers=_h("owner1"))
    assert got.status_code == 200 and "failing" in got.get_json()


def test_the_backup_marks_the_monitors_row_only_after_a_good_restore(tmp_path):
    """`scripts/db_backup.sh mark`, the night's one write, is the row `failing` reads."""
    import os
    import subprocess  # nosec B404 - runs our own script
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "mongosh"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$@" > "{tmp_path}/mark-args"\n', encoding="utf-8")
    stub.chmod(0o755)

    def run(name):
        env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", "HOME": str(tmp_path),
               "MONGODB_URI": "mongodb+srv://u:p@cluster0.example.net/", "MONGODB_DB_NAME": name}
        return subprocess.run(["bash", str(root / "scripts" / "db_backup.sh"), "mark"],  # nosec B603 B607
                              env=env, capture_output=True, text=True, timeout=30)

    done = run("sandy")
    assert done.returncode == 0, done.stderr
    args = (tmp_path / "mark-args").read_text(encoding="utf-8")
    assert f"getSiblingDB('sandy').{monitor.COLL}.updateOne({{_id: 'backup'}}" in args
    assert "p@cluster0" not in done.stdout + done.stderr
    assert run("x');drop(").returncode != 0
    flow = (root / ".github" / "workflows" / "db-backup.yml").read_text(encoding="utf-8")
    assert flow.index("scripts/db_backup.sh verify") < flow.index("scripts/db_backup.sh mark")

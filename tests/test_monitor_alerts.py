"""The monitor's alerts (`monitor.tick`): a push to the owner only, once until it is solved and
once when it is; a robot's goes to the account it is paired with, and to nobody else."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import mongomock
import pytest

from app.brain import lang
from app.features import monitor
from app.utils import circuit_breaker

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
OWNER, OTHER = "owner1", "u2"


@pytest.fixture()
def world(monkeypatch):
    db = mongomock.MongoClient().db
    monkeypatch.setattr(monitor, "get_db", lambda: db)
    monkeypatch.setattr(monitor, "_in_row", {})
    from app import config
    from app.features import notify_prefs, push_tokens_store
    from app.services import apns, schedule_runner
    monkeypatch.setattr(config, "SANDY_OWNER_ACCOUNTS", OWNER)
    monkeypatch.setenv("SANDY_FLAGS", '{"monitor_alerts": "all"}')
    monkeypatch.setattr(schedule_runner, "health", lambda: {})
    monkeypatch.setattr(lang, "for_user", lambda uid: "en" if uid == OTHER else "ar")
    monkeypatch.setattr(notify_prefs, "push_rule", lambda uid, kind, at=None: (True, False))
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: [f"tok-{uid}"])
    sent = []
    monkeypatch.setattr(apns, "send", lambda token, title, body, data=None, silent=False, category=None:
                        sent.append((token, title, body, data)) or (True, "ok"))
    return db, sent


def _fail_voice():
    for _ in range(monitor.FAILS_IN_ROW):
        monitor.note("voice", False)


def test_a_failure_is_told_once_to_the_owner_and_once_when_solved(world):
    db, sent = world
    _fail_voice()
    monitor.tick(db, NOW)
    monitor.tick(db, NOW + timedelta(minutes=2))
    assert [(t, d["what"]) for t, _, _, d in sent] == [("tok-owner1", "voice")]
    assert sent[0][1] == monitor.SAY["voice"]["ar"][0]
    monitor.note("voice", True)
    monitor.tick(db, NOW + timedelta(minutes=30))
    monitor.tick(db, NOW + timedelta(minutes=32))
    assert len(sent) == 2
    token, title, body, data = sent[1]
    assert token == "tok-owner1" and data == {"kind": "alert", "what": "voice"}
    assert monitor.SAY["voice"]["ar"][0] in title and "٣٠" in body


@pytest.mark.parametrize("what", ["voice", "browser", "model"])
def test_a_restart_in_an_outage_is_not_the_end_of_it(world, monkeypatch, what):
    db, sent = world
    if what == "model":
        monkeypatch.setattr(circuit_breaker, "states", lambda: {monitor.MODEL_BREAKER: "OPEN"})
    for _ in range(monitor.FAILS_IN_ROW):
        monitor.note(what, False)
    monitor.tick(db, NOW)
    assert len(sent) == 1
    monitor._in_row.clear()             # another process: nothing counted yet
    monkeypatch.setattr(circuit_breaker, "states", lambda: {})
    monkeypatch.setattr(circuit_breaker, "answered", lambda name: False)
    monitor.tick(db, NOW + timedelta(minutes=8))
    monitor.note(what, False)
    monitor.tick(db, NOW + timedelta(minutes=10))
    assert len(sent) == 1
    monitor.note(what, True)
    monkeypatch.setattr(circuit_breaker, "answered", lambda name: True)
    monitor.tick(db, NOW + timedelta(minutes=12))
    monitor.tick(db, NOW + timedelta(minutes=14))
    assert len(sent) == 2 and "١٢ دقيقة" in sent[1][2]


@pytest.mark.parametrize("minutes, said", [(1, "بعد دقيقة"), (2, "دقيقتين"), (8, "٨ دقايق"), (11, "١١ دقيقة")])
def test_how_long_it_lasted_is_counted_as_people_count(minutes, said):
    with lang.using("ar"):
        assert said in monitor._words("voice", minutes)[1]
    with lang.using("en"):
        assert "one minute" in monitor._words("voice", 1)[1]


def test_the_same_problem_after_it_was_solved_is_told_again(world):
    db, sent = world
    _fail_voice()
    monitor.tick(db, NOW)
    monitor.note("voice", True)
    monitor.tick(db, NOW + timedelta(minutes=5))
    _fail_voice()
    monitor.tick(db, NOW + timedelta(minutes=10))
    assert len(sent) == 3


def test_two_ticks_at_once_tell_it_once(world):
    db, sent = world
    assert monitor._open(db, "voice", "voice", [OWNER], NOW)
    assert not monitor._open(db, "voice", "voice", [OWNER], NOW)
    assert monitor._close(db, "voice", NOW) and not monitor._close(db, "voice", NOW)


def test_a_robot_goes_to_its_own_account_only_and_says_when_it_is_back(world):
    db, sent = world
    db["sandy_nodes"].insert_one({"node_id": "n1", "user_id": OTHER,
                                  "last_seen": NOW - timedelta(minutes=12)})
    monitor.tick(db, NOW)
    monitor.tick(db, NOW + timedelta(minutes=2))
    assert [(t, d["what"]) for t, _, _, d in sent] == [("tok-u2", "robot")]
    assert sent[0][1] == monitor.SAY["robot"]["en"][0]
    db["sandy_nodes"].update_one({"node_id": "n1"},
                                 {"$set": {"last_seen": NOW + timedelta(minutes=20)}})
    monitor.tick(db, NOW + timedelta(minutes=20, seconds=10))
    assert [t for t, *_ in sent] == ["tok-u2", "tok-u2"]
    assert sent[1][1].startswith("Solved") and "20" in sent[1][2]


def test_nobody_else_hears_of_the_servers_failures(world, monkeypatch):
    db, sent = world
    monkeypatch.setattr(monitor, "_owners", lambda: [])
    _fail_voice()
    monitor.tick(db, NOW)
    assert sent == []


def test_off_by_default(world, monkeypatch):
    db, sent = world
    monkeypatch.delenv("SANDY_FLAGS")
    _fail_voice()
    monitor.tick(db, NOW)
    assert sent == [] and db[monitor.COLL].find_one({"_id": "alert:voice"})["open"] is True


def test_an_alert_no_phone_took_is_told_when_one_can_and_solved_only_once_told(world, monkeypatch):
    db, sent = world
    monkeypatch.delenv("SANDY_FLAGS")
    monitor.note("browser", True)
    _fail_voice()
    monitor.tick(db, NOW)
    monkeypatch.setenv("SANDY_FLAGS", '{"monitor_alerts": "all"}')
    monitor.tick(db, NOW + timedelta(minutes=2))
    monitor.tick(db, NOW + timedelta(minutes=4))
    assert [d["what"] for *_, d in sent] == ["voice"] and sent[0][1] == monitor.SAY["voice"]["ar"][0]
    # Never told (the switch off all along): solved says nothing either.
    for _ in range(monitor.FAILS_IN_ROW):
        monitor.note("browser", False)
    monkeypatch.delenv("SANDY_FLAGS")
    monitor.tick(db, NOW + timedelta(minutes=6))
    monitor.note("browser", True)
    monkeypatch.setenv("SANDY_FLAGS", '{"monitor_alerts": "all"}')
    monitor.tick(db, NOW + timedelta(minutes=8))
    assert [d["what"] for *_, d in sent] == ["voice"]


def test_a_robot_unpaired_while_gone_is_closed_with_nothing_said(world):
    db, sent = world
    db["sandy_nodes"].insert_one({"node_id": "n1", "user_id": OTHER,
                                  "last_seen": NOW - timedelta(minutes=12)})
    monitor.tick(db, NOW)
    db["sandy_nodes"].update_one({"node_id": "n1"}, {"$set": {"user_id": "someone-else",
                                                             "last_seen": NOW - timedelta(days=2)}})
    monitor.tick(db, NOW + timedelta(minutes=2))
    assert len(sent) == 1
    assert db[monitor.COLL].find_one({"_id": "alert:robot:n1"})["open"] is False


def test_his_robots_alert_goes_with_his_account():
    from app.features import account_delete
    assert monitor.COLL in account_delete._BY_USER


def test_every_alert_has_both_languages_with_the_same_slots():
    import string
    for key, versions in monitor.SAY.items():
        assert set(versions) == {"ar", "en"}, key
        slots = [{f for _, f, _, _ in string.Formatter().parse(" ".join(v)) if f}
                 for v in versions.values()]
        assert slots[0] == slots[1], key


def test_a_row_and_a_push_carry_no_words_of_anyone(world):
    db, sent = world
    db["sandy_nodes"].insert_one({"node_id": "n1", "user_id": OTHER, "name": "private name",
                                  "last_seen": NOW - timedelta(minutes=12)})
    monitor.tick(db, NOW)
    row = db[monitor.COLL].find_one({"_id": "alert:robot:n1"})
    assert set(row) == {"_id", "kind", "what", "to", "open", "since", "told", "user_id"}
    assert "private name" not in repr(sent)


class _Down:
    """A database that does not answer, as the driver says it."""

    def command(self, *a, **k):
        from pymongo.errors import ServerSelectionTimeoutError
        raise ServerSelectionTimeoutError("no server")

    def __getitem__(self, name):
        raise AssertionError("nothing is read from a database that does not answer")


def test_the_database_down_is_kept_in_memory_and_its_end_told_with_how_long(world, monkeypatch):
    db, sent = world
    monkeypatch.setattr(monitor, "_db_down_since", None)
    monitor.tick(_Down(), NOW)
    monitor.tick(_Down(), NOW + timedelta(minutes=2))
    assert sent == []
    monitor.tick(db, NOW + timedelta(minutes=30))
    monitor.tick(db, NOW + timedelta(minutes=32))
    assert [(t, d["what"]) for t, _, _, d in sent] == [("tok-owner1", "database")]
    assert monitor.SAY["database"]["ar"][0] in sent[0][1] and "٣٠" in sent[0][2]


def test_health_says_the_database_is_down_so_the_outside_check_mails(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    got = create_app(mongo_db=_Down()).test_client().get("/health")
    assert got.status_code == 503 and got.get_json()["mongo"]["ok"] is False


def test_a_robot_gone_in_his_quiet_hours_is_told_once_they_end_if_still_gone(world, monkeypatch):
    db, sent = world
    from app.features import notify_prefs
    quiet_until = NOW + timedelta(hours=1)
    monkeypatch.setattr(notify_prefs, "push_rule",
                        lambda uid, kind, at=None: (True, at is not None and at < quiet_until))
    db["sandy_nodes"].insert_many([
        {"node_id": "n1", "user_id": OTHER, "last_seen": NOW - timedelta(minutes=12)},
        {"node_id": "n2", "user_id": "u3", "last_seen": NOW - timedelta(minutes=12)}])
    monitor.tick(db, NOW)
    monitor.tick(db, NOW + timedelta(minutes=30))
    assert sent == []
    # The second is back before morning, and stays: nothing is said of it at all.
    db["sandy_nodes"].update_one({"node_id": "n2"},
                                 {"$set": {"last_seen": quiet_until + timedelta(minutes=3)}})
    monitor.tick(db, NOW + timedelta(minutes=40, seconds=10))
    monitor.tick(db, quiet_until + timedelta(minutes=1))
    monitor.tick(db, quiet_until + timedelta(minutes=3))
    assert [(t, d["what"]) for t, _, _, d in sent] == [("tok-u2", "robot")]

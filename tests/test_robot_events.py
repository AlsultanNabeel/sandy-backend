"""What happened on his robot, kept thirty days (`features/robot_events.py`, 16 Dec 2026).

The robot kept no log a person could read without a cable, and the heartbeat carries only the
last of everything: when the radio cut out or the robot went down, nothing said why. Now the
board's own events (`sandy/node/<id>/event`) and what the heartbeat says (it went, it came back,
it restarted) are kept one row each under the account that owns the robot, gone after
`KEEP_DAYS`, and read back in his scope only, from the app and by her tool.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.features import robot_events as RE
from app.integrations import mqtt_ingest
from app.utils.user_profiles import active_user_profile_context

MINE, THEIRS = "8421", "9001"


def beat(node: str, online: bool = True, retained: bool = False, **tel) -> None:
    body = {"online": online, "uptime": 100, **tel}
    mqtt_ingest._handle_message(f"sandy/node/{node}/status", json.dumps(body).encode(), retained)


def event(node: str, retained: bool = False, **body) -> None:
    mqtt_ingest._handle_message(f"sandy/node/{node}/event", json.dumps(body).encode(), retained)


@pytest.fixture
def db(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr(RE, "_rate", {})
    for node, uid in ((MINE, "userA"), (THEIRS, "userB")):
        brain_db["sandy_nodes"].insert_one({"node_id": node, "user_id": uid, "label": "ساندي",
                                            "outputs": [], "online": True,
                                            "telemetry": {"boots": 5, "uptime": 50}})
    return brain_db


def mine(**kw):
    with active_user_profile_context(A):
        return RE.recent(**kw)


def test_a_boards_event_is_kept_under_its_owner(db):
    event(MINE, k="radio", why="wake_closed", d="for a call", up=12000)
    rows = mine()
    assert [(r["kind"], r["why"], r["detail"], r["up_s"]) for r in rows] == [
        ("radio", "wake_closed", "for a call", 12)]
    with active_user_profile_context(B):
        assert RE.recent() == []


def test_nobodys_board_a_stored_copy_and_rubbish_are_not_kept(db):
    event("7777", k="wake", why="heard")
    event(MINE, retained=True, k="wake", why="heard")
    event(MINE, k="nonsense", why="x")
    event(MINE, k="wake", why="Not A Word!")
    mqtt_ingest._handle_message(f"sandy/node/{MINE}/event", b"not json")
    assert [(r["kind"], r["why"]) for r in mine()] == [("wake", "")]
    assert db[RE.COLL].count_documents({"node_id": "7777"}) == 0


def test_the_detail_is_printable_and_short(db):
    event(MINE, k="crash", why="panic", d="task voice\x00 pc 0x4200abcd " + "bt " * 200)
    d = mine()[0]["detail"]
    assert "\x00" not in d and len(d) == 160 and d.startswith("task voice pc 0x4200abcd")


def test_the_boards_own_time_is_taken_when_it_is_believable(db):
    when = datetime.now(timezone.utc) - timedelta(minutes=5)
    event(MINE, k="status", why="link_lost", t=int(when.timestamp()))
    event(MINE, k="status", why="no_wifi", t=1)   # a clock not set yet: ours
    rows = {r["why"]: datetime.fromisoformat(r["at"]) for r in mine()}
    assert abs((rows["link_lost"] - when).total_seconds()) < 2
    assert abs((rows["no_wifi"] - datetime.now(timezone.utc)).total_seconds()) < 5


def test_a_flooding_board_is_cut_at_its_minute(db):
    for _ in range(RE.PER_MINUTE + 20):
        event(MINE, k="wake", why="heard")
    assert len(mine(limit=500)) == RE.PER_MINUTE


def test_the_heartbeat_says_it_went_came_back_and_restarted(db):
    beat(MINE, online=False, retained=True)   # the broker's will
    beat(MINE, boots=6, boot=4)               # back, one restart more, a panic
    kinds = [(r["kind"], r["why"]) for r in reversed(mine())]
    assert kinds == [("offline", "heartbeat_will"), ("online", ""), ("boot", "panic")]


def test_a_board_that_sends_its_own_boot_is_not_counted_twice(db):
    beat(MINE, boots=6, boot=3, capabilities=["events"])
    assert [r["kind"] for r in mine()] == []


def test_a_stored_heartbeat_is_not_a_restart(db):
    beat(MINE, retained=True, boots=6, boot=4)
    assert mine() == []


def test_days_and_kinds_narrow_it(db):
    event(MINE, k="wake", why="heard")
    event(MINE, k="boot", why="brownout")
    db[RE.COLL].update_one({"kind": "wake"}, {"$set": {"at": datetime.now(timezone.utc)
                                                       - timedelta(days=3)}})
    assert [r["kind"] for r in mine(days=1)] == ["boot"]
    assert [r["kind"] for r in mine(days=7, kind="wake,crash")] == ["wake"]


def test_kept_thirty_days_and_erased_with_the_account():
    from app.features import account_delete
    assert RE.KEEP_DAYS == 30
    assert RE.COLL in account_delete.__dict__.get("TENANT_COLLECTIONS", ()) or \
        RE.COLL in open(account_delete.__file__, encoding="utf-8").read()


def test_its_indexes(db):
    RE.init(db)
    ttl = [ix for ix in db[RE.COLL].index_information().values()
           if ix.get("expireAfterSeconds") == 30 * 24 * 3600]
    assert ttl and ttl[0]["key"] == [("at", 1)]


def test_reset_reasons_are_words():
    assert RE.reset_reason(1) == "power_on" and RE.reset_reason(4) == "panic"
    assert RE.reset_reason(6) == "task_watchdog" and RE.reset_reason(9) == "brownout"
    assert RE.reset_reason(99) == "unknown" and RE.reset_reason("x") == "unknown"


def test_the_listener_subscribes_to_it():
    src = open(mqtt_ingest.__file__, encoding="utf-8").read()
    assert '_EVENT_SUB = "sandy/node/+/event"' in src
    assert "(_EVENT_SUB, 1)" in src


@pytest.fixture()
def c(monkeypatch, db):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    from app.features import usage_store
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    return create_app(mongo_db=db).test_client()


def _h(uid="userA"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def test_the_app_reads_his_own_and_only_his(c, db):
    event(MINE, k="radio", why="wake_closed")
    event(THEIRS, k="boot", why="panic")
    r = c.get("/api/robot/events?days=2", headers=_h())
    assert r.status_code == 200
    body = r.get_json()
    assert body["keep_days"] == 30
    assert [(e["kind"], e["why"]) for e in body["events"]] == [("radio", "wake_closed")]
    assert c.get("/api/robot/events").status_code == 401

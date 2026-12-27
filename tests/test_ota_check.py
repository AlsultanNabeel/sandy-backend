"""«Check for updates» from the app (`features/ota_check.py`, `POST /api/nodes/<id>/ota`).

The button reaches hardware in somebody's home and may restart it, so the tests pin who can
press it (the robot's owner, never another account), when it sends nothing (switch off,
robot offline) and that nothing the caller sends reaches the board (the payload is empty;
the firmware never takes a URL from it).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import mongomock
import pytest

from app.features import device_store, node_store, ota_check
from app.integrations.robot_link import Sent
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture()
def robots(monkeypatch):
    """Two accounts, each with its own robot online, the switch on for both, and every
    command captured instead of sent."""
    from app import db as appdb

    d = mongomock.MongoClient().db
    device_store.init_device_store(d)
    node_store.init_node_store(d)
    now = datetime.now(timezone.utc)
    d["sandy_nodes"].insert_many([
        {"node_id": "8421", "user_id": "u1", "online": True, "last_seen": now,
         "firmware_version": "0.13.10"},
        {"node_id": "9999", "user_id": "u2", "online": True, "last_seen": now,
         "firmware_version": "0.13.9"},
    ])
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({ota_check.FLAG: ["u1", "u2"]}))
    sent = []

    class _Publisher:
        def send_service(self, address, payload):
            if address.split("/")[0] in ("8421", "9999"):   # not another test's late thread
                sent.append((address, payload))
            return Sent(True)

    monkeypatch.setattr("app.integrations.robot_link.get_robot_link",
                        lambda: _Publisher())
    yield d, sent
    appdb.reset()


def _press(db, uid, node_id="8421"):
    from app.api.auth_handlers import make_token
    from app.api.server import create_app

    c = create_app(mongo_db=db).test_client()
    return c.post(f"/api/nodes/{node_id}/ota", json={},
                  headers={"Authorization": f"Bearer {make_token('user', uid)}"})


def test_the_owner_asks_his_own_robot_to_check(robots):
    db, sent = robots
    r = _press(db, "u1")
    assert r.status_code == 200
    assert r.get_json() == {"ok": True, "sent": True, "firmware_version": "0.13.10"}
    # Empty: the board takes `ota` as "check now" and never a URL from the message.
    assert sent == [("8421/ota", "")]


def test_another_account_can_never_ask_someone_elses_robot(robots):
    """Account B pressing on account A's robot id is not found, and nothing leaves the
    server; asking his own robot afterwards still works, so the refusal was ownership."""
    db, sent = robots
    r = _press(db, "u2", node_id="8421")
    assert r.status_code == 404 and r.get_json()["error"] == "not_found"
    assert sent == []
    assert _press(db, "u2", node_id="9999").status_code == 200
    assert sent == [("9999/ota", "")]


def test_an_offline_robot_is_said_to_be_offline_and_not_sent_to(robots):
    db, sent = robots
    db["sandy_nodes"].update_one({"node_id": "8421"}, {"$set": {"online": False}})
    r = _press(db, "u1")
    assert r.status_code == 409 and r.get_json()["error"] == "offline"
    assert sent == []


def test_the_switch_is_off_by_default(robots, monkeypatch):
    db, sent = robots
    monkeypatch.delenv("SANDY_FLAGS")
    r = _press(db, "u1")
    assert r.status_code == 404 and r.get_json()["error"] == "off"
    assert sent == []


def test_an_ask_the_robot_never_took_is_not_called_sent(robots, monkeypatch):
    db, _ = robots

    class _Refusing:
        def send_service(self, address, payload):
            return Sent(False, "no_answer")

    monkeypatch.setattr("app.integrations.robot_link.get_robot_link",
                        lambda: _Refusing())
    r = _press(db, "u1")
    assert r.status_code == 503 and r.get_json()["error"] == "not_sent"


def test_every_press_leaves_a_trace_row_for_its_owner(robots):
    db, _ = robots
    _press(db, "u1")
    rows = list(db["sandy_traces"].find({"user_id": "u1"}))
    assert len(rows) == 1 and rows[0]["routed_by"] == "ota_check"
    assert [t["name"] for t in rows[0]["tools"]] == ["ota_check"]
    assert db["sandy_traces"].count_documents({"user_id": "u2"}) == 0


def test_the_link_takes_ota_as_a_service_channel(monkeypatch):
    """`send_service` is an exact allowlist; without `ota` on it the endpoint would
    answer not_sent for every robot."""
    from app.integrations.robot_link import RobotLinks

    out = []
    p = RobotLinks()
    monkeypatch.setattr(p, "_command", lambda address, value: out.append(address) or Sent(True))
    assert not p.send_service("8421/ota", "")   # in nobody's name
    with active_user_profile_context({"chat_id": "u1"}):
        assert p.send_service("8421/ota", "")
    assert out == ["8421/ota"]


# ── One ask a minute per robot ──────────────────────────────────────────────

def test_a_second_press_within_the_minute_sends_nothing(robots):
    """A check downloads and may restart her: a held-down button is one ask, not a burst."""
    db, sent = robots
    assert _press(db, "u1").status_code == 200
    r = _press(db, "u1")
    assert r.status_code == 429 and r.get_json()["error"] == "already_asked"
    assert sent == [("8421/ota", "")]


def test_the_robot_can_be_asked_again_once_the_minute_is_over(robots):
    from datetime import timedelta

    db, sent = robots
    assert _press(db, "u1").status_code == 200
    db[ota_check.COLLECTION].update_one(
        {"_id": "8421"},
        {"$set": {"at": datetime.now(timezone.utc) - timedelta(seconds=ota_check.ASK_EVERY_S + 1)}})
    assert _press(db, "u1").status_code == 200
    assert len(sent) == 2


def test_the_minute_is_each_robots_own(robots):
    db, sent = robots
    assert _press(db, "u1").status_code == 200
    assert _press(db, "u2", node_id="9999").status_code == 200
    assert [t for t, _ in sent] == ["8421/ota", "9999/ota"]


def test_another_account_pressing_does_not_use_up_the_owners_minute(robots):
    """Ownership is checked before the minute is taken, so a stranger hammering a robot id
    cannot keep its owner from asking."""
    db, sent = robots
    assert _press(db, "u2", node_id="8421").status_code == 404
    assert _press(db, "u1").status_code == 200
    assert sent == [("8421/ota", "")]


def test_an_ask_that_never_left_gives_the_minute_back(robots, monkeypatch):
    db, sent = robots
    answers = iter([False, True])

    class _OnceRefusing:
        def send_service(self, address, payload):
            ok = next(answers)
            if ok:
                sent.append((address, payload))
            return Sent(ok, "" if ok else "no_answer")

    monkeypatch.setattr("app.integrations.robot_link.get_robot_link",
                        lambda: _OnceRefusing())
    assert _press(db, "u1").status_code == 503
    assert _press(db, "u1").status_code == 200
    assert sent == [("8421/ota", "")]


def test_without_mongo_the_minute_still_holds_in_this_process(monkeypatch):
    monkeypatch.setattr(ota_check, "get_db", lambda: None)
    monkeypatch.setattr(ota_check, "_memory", {})
    assert ota_check.take_slot("8421") is True
    assert ota_check.take_slot("8421") is False
    ota_check._give_back("8421")
    assert ota_check.take_slot("8421") is True


# ── «Update now»: install even on a weak signal ─────────────────────────────

def _force(db, uid, node_id="8421"):
    from app.api.auth_handlers import make_token
    from app.api.server import create_app

    c = create_app(mongo_db=db).test_client()
    return c.post(f"/api/nodes/{node_id}/ota", json={"force": True},
                  headers={"Authorization": f"Bearer {make_token('user', uid)}"})


def test_update_now_sends_force_and_nothing_else(robots):
    db, sent = robots
    assert _force(db, "u1").status_code == 200
    assert sent == [("8421/ota", "force")]


def test_only_a_true_force_forces(robots):
    """A string or a number in `force` is a plain check: the board must never be forced by
    something the app did not mean."""
    from app.api.auth_handlers import make_token
    from app.api.server import create_app

    db, sent = robots
    c = create_app(mongo_db=db).test_client()
    r = c.post("/api/nodes/8421/ota", json={"force": "yes"},
               headers={"Authorization": f"Bearer {make_token('user', 'u1')}"})
    assert r.status_code == 200 and sent == [("8421/ota", "")]


def test_update_now_is_for_the_owners_own_robot_only(robots):
    db, sent = robots
    assert _force(db, "u2", node_id="8421").status_code == 404
    assert sent == []


def test_update_now_on_an_offline_robot_is_said_and_not_sent(robots):
    db, sent = robots
    db["sandy_nodes"].update_one({"node_id": "8421"}, {"$set": {"online": False}})
    r = _force(db, "u1")
    assert r.status_code == 409 and r.get_json()["error"] == "offline" and sent == []


def test_update_now_has_its_own_minute(robots):
    """A check that found the signal too weak can be followed at once by «update now», and
    «update now» held down is still one ask."""
    db, sent = robots
    assert _press(db, "u1").status_code == 200
    assert _force(db, "u1").status_code == 200
    r = _force(db, "u1")
    assert r.status_code == 429 and r.get_json()["error"] == "already_asked"
    assert sent == [("8421/ota", ""), ("8421/ota", "force")]


def test_update_now_is_off_with_the_switch_off(robots, monkeypatch):
    db, sent = robots
    monkeypatch.delenv("SANDY_FLAGS")
    assert _force(db, "u1").status_code == 404 and sent == []


def test_update_now_is_on_its_trace_row(robots):
    db, _ = robots
    _force(db, "u1")
    rows = list(db["sandy_traces"].find({"user_id": "u1"}))
    assert len(rows) == 1 and rows[0]["routed_by"] == "ota_check"

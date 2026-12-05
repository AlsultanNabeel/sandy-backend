"""The owner re-keys his robot from the app: `POST /api/devices/<node_id>/rekey` opens its
enrolment window again (`device_keys.reopen_enrolment`). Only the account that paired it,
signed in, and as rate limited as pairing (the window lets the shared key in)."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from brain_fakes import brain_db  # noqa: F401 — fixture

NODE = "8421"


@pytest.fixture()
def c(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    brain_db["sandy_nodes"].insert_one({"node_id": NODE, "user_id": "userA",
                                        "last_seen": datetime.now(timezone.utc)})
    return create_app(mongo_db=brain_db).test_client()


def _h(uid):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def test_the_owner_reopens_his_robots_key_window(c):
    from app.features import device_keys

    r = c.post(f"/api/devices/{NODE}/rekey", headers=_h("userA"))
    assert r.status_code == 200 and r.get_json()["ok"] is True
    assert device_keys.enrolment_open(NODE)


def test_the_route_asks_for_the_callers_own_node(c, monkeypatch):
    from app.features import device_keys

    asked = []
    monkeypatch.setattr(device_keys, "reopen_enrolment",
                        lambda user_id, node_id: asked.append((user_id, node_id)) or True)
    assert c.post(f"/api/devices/{NODE}/rekey", headers=_h("userA")).status_code == 200
    assert asked == [("userA", NODE)]


def test_another_accounts_robot_is_not_found_and_its_window_stays_shut(c):
    from app.features import device_keys

    r = c.post(f"/api/devices/{NODE}/rekey", headers=_h("userB"))
    assert r.status_code == 404 and r.get_json()["error"] == "not_found"
    assert not device_keys.enrolment_open(NODE)


def test_no_sign_in_is_refused(c):
    from app.features import device_keys

    assert c.post(f"/api/devices/{NODE}/rekey").status_code == 401
    assert not device_keys.enrolment_open(NODE)


def test_it_is_rate_limited_like_pairing(c, monkeypatch):
    from app.api import auth_handlers
    from app.features import device_keys

    scopes = []
    monkeypatch.setattr(auth_handlers, "check_rate_limit",
                        lambda who, scope="login": scopes.append((who, scope)) or (False, 0))
    r = c.post(f"/api/devices/{NODE}/rekey", headers=_h("userA"))
    assert r.status_code == 429 and r.get_json()["error"] == "too_many_attempts"
    assert scopes == [("userA", "node_rekey")] and not device_keys.enrolment_open(NODE)

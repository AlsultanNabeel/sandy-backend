"""Nothing of his reaches the AI services before he agreed (App Store guideline 5.1.2(i)).

The app asks once, before anything else, naming what goes where; his yes is kept on the
account (`sandy_users.ai_consent`, the version he agreed to and when), so a new phone or a
reinstall does not ask again, and a new version of what is sent asks everyone again. The
sign-in answer and `GET /api/onboarding` say whether it is still needed, so the app routes
from the server's word, not a guess.
"""
from __future__ import annotations

import mongomock
import pytest

from app.api.auth_handlers import make_token
from app.features import account_delete, users_store


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    db = mongomock.MongoClient().db
    client = create_app(mongo_db=db).test_client()
    uid = users_store.create_email_user("a@b.c", "hash")["_id"]
    return client, db, uid


def _h(uid):
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def test_a_new_account_is_asked(env):
    client, _, uid = env
    assert client.get("/api/onboarding", headers=_h(uid)).get_json()["consent_needed"] is True


def test_his_yes_is_kept_on_the_account(env):
    client, db, uid = env
    r = client.post("/api/consent", headers=_h(uid))
    assert r.status_code == 200
    assert client.get("/api/onboarding", headers=_h(uid)).get_json()["consent_needed"] is False
    kept = db.sandy_users.find_one({"_id": uid})["ai_consent"]
    assert kept["version"] == users_store.AI_CONSENT_VERSION and kept["at"]


def test_a_new_version_asks_again(env):
    client, db, uid = env
    db.sandy_users.update_one({"_id": uid}, {"$set": {
        "ai_consent": {"version": users_store.AI_CONSENT_VERSION - 1}}})
    assert client.get("/api/onboarding", headers=_h(uid)).get_json()["consent_needed"] is True


def test_only_he_can_agree(env):
    client, _, _ = env
    assert client.post("/api/consent").status_code == 401


def test_the_sign_in_answer_says_whether_he_is_asked(env):
    client, _, _ = env
    r = client.post("/api/auth/email/register", json={"email": "n@b.c", "password": "longenough1"})
    assert r.status_code == 200 and r.get_json()["consent_needed"] is True
    uid = r.get_json()["user_id"]
    client.post("/api/consent", headers=_h(uid))
    r = client.post("/api/auth/email/login", json={"email": "n@b.c", "password": "longenough1"})
    assert r.get_json()["consent_needed"] is False


def test_a_reset_keeps_his_yes(env):
    _, db, uid = env
    users_store.set_ai_consent(uid)
    assert account_delete.wipe_account_data(uid)["ok"]
    assert not users_store.needs_ai_consent(db.sandy_users.find_one({"_id": uid}))

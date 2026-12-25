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
    from werkzeug.security import generate_password_hash
    users_store.create_email_user("n@b.c", generate_password_hash("longenough1"))
    r = client.post("/api/auth/email/login", json={"email": "n@b.c", "password": "longenough1"})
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


# ── Every surface waits for it, not only the app's screens ─────────────────────────────
# Siri's «اسأل ساندي» and the share sheet use a kept token without the app; the server is
# the one place every surface passes, so it refuses there.

def test_the_chat_refuses_an_account_that_has_not_agreed(env):
    client, _, uid = env
    for path, body in (("/api/agent", {"message": "مرحبا"}), ("/api/summary", {"text": "x"})):
        r = client.post(path, json=body, headers=_h(uid))
        assert r.status_code == 403 and r.get_json()["error"] == "consent_needed", path


def test_his_data_waits_too(env):
    client, _, uid = env
    assert client.get("/api/items", headers=_h(uid)).status_code == 403
    client.post("/api/consent", headers=_h(uid))
    assert client.get("/api/items", headers=_h(uid)).status_code == 200


def test_what_the_consent_screen_needs_stays_open(env):
    client, _, uid = env
    for path in ("/api/onboarding", "/api/features", "/api/account"):
        assert client.get(path, headers=_h(uid)).status_code == 200, path


def test_every_open_route_exists(env):
    from app.api import auth_handlers
    client, _, _ = env
    routes = {(m, r.rule) for r in client.application.url_map.iter_rules() for m in r.methods}
    assert auth_handlers.CONSENT_FREE <= routes


def test_the_app_s_call_waits_for_it(env):
    import json

    from app.api.voice_ws import handshake
    _, _, uid = env

    class _WS:
        def __init__(self):
            self.sent = []

        def receive(self, timeout=None):
            return json.dumps({"type": "hello", "token": make_token("user", user_id=uid)})

        def send(self, data):
            self.sent.append(json.loads(data))

    ws = _WS()
    assert not handshake._authenticate(ws, "t")
    assert ws.sent[-1] == {"type": "error", "msg": "consent_needed"}
    users_store.set_ai_consent(uid)
    assert handshake._authenticate(_WS(), "t")


def test_a_row_that_cannot_be_read_lets_the_request_through(env, monkeypatch):
    """A database hiccup must not send everyone back to the consent screen, nor fail every
    request: the consent check passes it on, as its own words say."""
    from pymongo.errors import PyMongoError
    from app.api import auth_handlers
    client, _, uid = env

    def broken(_uid):
        raise PyMongoError("down")
    monkeypatch.setattr(users_store, "get_user", broken)
    with client.application.test_request_context("/api/items"):
        assert auth_handlers._waits_for_consent(uid) is False


def test_the_refusal_says_what_to_do_in_his_language(env):
    """Siri and the share sheet have no consent screen: they show the refusal's own sentence,
    which had none, so he was told only that something went wrong."""
    client, _, uid = env
    ar, en = (client.post("/api/agent", json={"message": "x"}, headers={**_h(uid), "X-Lang": code})
              .get_json()["message"] for code in ("ar", "en"))
    assert "وافق" in ar and "agree" in en


def test_a_call_goes_on_when_the_row_cannot_be_read(env, monkeypatch):
    """The call asks the same question as a request, so a database hiccup does not end it."""
    from pymongo.errors import PyMongoError
    from app.api import auth_handlers
    _, _, uid = env

    def broken(_uid):
        raise PyMongoError("down")
    monkeypatch.setattr(users_store, "get_user", broken)
    assert auth_handlers.consent_missing(uid) is False

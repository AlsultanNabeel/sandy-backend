"""Who may open an account (B3-04), many passwords at once (B3-05), signing the other devices out
(B7b-09), the owner's tier read again (B3-11), confirmation mails counted before they go (B7b-10)."""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from brain_fakes import brain_db  # noqa: F401

from app import config
from app.api import auth_handlers, email_auth_api, social_auth_api
from app.features import push_tokens_store, users_store
from app.notify import mail

PASSWORD = "correct horse"


@pytest.fixture
def client(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    monkeypatch.setattr(email_auth_api, "generate_password_hash", lambda p: "h:" + p)
    monkeypatch.setattr(email_auth_api, "check_password_hash", lambda h, p: h == "h:" + p)
    return create_app(mongo_db=brain_db).test_client()


def _email(client, what, email="new@example.com", password=PASSWORD, **headers):
    return client.post(f"/api/auth/email/{what}", json={"email": email, "password": password}, headers=headers)


@pytest.mark.parametrize("signup, email, opened", [
    ("", "new@example.com", False), ("", "Boss@example.com", True), ("open", "new@example.com", True),
    ("friend@example.com, NEW@example.com", "new@example.com", True), ("friend@example.com", "new@example.com", False)])
def test_a_new_account_opens_only_on_an_address_he_lets_in(client, brain_db, monkeypatch, signup, email, opened):  # noqa: F811
    monkeypatch.setattr(config, "SANDY_SIGNUP", signup)
    monkeypatch.setattr(config, "SANDY_OWNER_EMAILS", "boss@example.com")
    monkeypatch.setattr(email_auth_api.email_codes, "ready", lambda: True)
    monkeypatch.setattr(email_auth_api.email_codes, "can_leave", lambda: True)
    monkeypatch.setattr(email_auth_api.email_codes, "send", lambda *a: True)
    monkeypatch.setattr(email_auth_api.email_codes, "take", lambda *a: True)

    def ask(language):
        return client.post("/api/auth/email/code", json={"email": email, "why": "signup"},
                           headers={"X-Lang": language})
    r = ask("en")
    assert (r.status_code == 200) is opened
    assert (_email(client, "confirm", email).status_code == 200) is opened
    assert brain_db.sandy_users.count_documents({}) == int(opened)
    if not opened:
        assert r.status_code == 403 and r.get_json()["error"] == "signup_closed" and "invitation" in r.get_json()["message"]
        assert "بدعوة" in ask("ar").get_json()["message"]


@pytest.mark.parametrize("provider", ["google", "apple"])
@pytest.mark.parametrize("verified", [True, False])
def test_google_and_apple_open_no_account_either_and_one_that_exists_still_signs_in(
        client, brain_db, monkeypatch, provider, verified):  # noqa: F811
    monkeypatch.setattr(config, "SANDY_SIGNUP", "")
    monkeypatch.setattr(social_auth_api, "_expected_audience", lambda *a: "aud")
    who = {"sub": "s1", "email": "x@example.com", "email_verified": verified}
    monkeypatch.setattr(social_auth_api, "_verify_id_token", lambda *a, **kw: who)

    def sign_in():
        return client.post(f"/api/auth/{provider}", json={"id_token": "t"})
    assert sign_in().status_code == 403 and brain_db.sandy_users.count_documents({}) == 0
    monkeypatch.setattr(config, "SANDY_SIGNUP", "x@example.com")
    assert sign_in().status_code == (200 if verified else 403)
    users_store.upsert_from_oauth(provider, "s1", email="x@example.com")
    monkeypatch.setattr(config, "SANDY_SIGNUP", "")
    assert sign_in().status_code == 200


def test_an_account_that_exists_signs_in_with_sign_up_closed(client, monkeypatch):
    users_store.create_email_user("old@example.com", "h:" + PASSWORD)
    monkeypatch.setattr(config, "SANDY_SIGNUP", "")
    assert _email(client, "login", "old@example.com").status_code == 200


def test_many_logins_at_once_hash_two_at_a_time_and_guess_no_more_than_one_by_one(client, monkeypatch):
    users_store.create_email_user("old@example.com", "h:" + PASSWORD)
    now, most, tried, lock = [0], [0], [], threading.Lock()

    def check(hashed, password):
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
            tried.append(password)
        time.sleep(0.05)
        with lock:
            now[0] -= 1
        return False
    monkeypatch.setattr(email_auth_api, "check_password_hash", check)
    app = client.application
    with ThreadPoolExecutor(16) as pool:
        codes = list(pool.map(lambda i: _email(app.test_client(), "login", "old@example.com", f"guess {i}").status_code,
                              range(16)))
    assert most[0] <= 2 and len(tried) <= auth_handlers.EMAIL_LOGIN_LIMITS["email_login_pair"]
    assert set(codes) == {401, 429}


def test_a_right_password_uses_nothing_up_and_a_full_house_is_said(client, monkeypatch):
    users_store.create_email_user("old@example.com", "h:" + PASSWORD)
    for _ in range(12):
        assert _email(client, "login", "old@example.com").status_code == 200
    monkeypatch.setattr(email_auth_api, "HASH_WAIT_S", 0.01)
    monkeypatch.setattr(email_auth_api, "_hashes", threading.BoundedSemaphore(1))
    with email_auth_api._hash_place():
        for _ in range(8):
            r = _email(client, "login", "old@example.com", **{"X-Lang": "en"})
            assert r.status_code == 429 and r.get_json()["error"] == "busy" and "busy" in r.get_json()["message"]
    assert _email(client, "login", "old@example.com").status_code == 200
    for _ in range(5):
        assert _email(client, "login", "old@example.com", "wrong one").status_code == 401
    assert _email(client, "login", "old@example.com").status_code == 429


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_the_other_devices_are_signed_out_and_this_one_goes_on(client, brain_db):  # noqa: F811
    uid = users_store.create_email_user("old@example.com", "h:" + PASSWORD)["_id"]
    mine, other = (_email(client, "login", "old@example.com").get_json()["token"] for _ in range(2))
    assert client.get("/api/account", headers=_bearer(other)).status_code == 200
    push_tokens_store.init_push_tokens_store(brain_db)
    for token in ("mine", "theirs"):
        push_tokens_store.register_token(uid, token)
    r = client.post("/api/account/sign-out-others", json={"push_token": "mine"}, headers=_bearer(mine))
    assert r.status_code == 200
    assert client.get("/api/account", headers=_bearer(other)).status_code == 401
    assert client.get("/api/account", headers=_bearer(mine)).status_code == 401
    assert client.get("/api/account", headers=_bearer(r.get_json()["token"])).status_code == 200
    assert push_tokens_store.tokens_for_user(uid) == ["mine"]


def test_an_old_token_that_signs_the_others_out_is_not_renewed_onto_the_dead_generation(client, monkeypatch):
    users_store.create_email_user("old@example.com", "h:" + PASSWORD)
    token = _email(client, "login", "old@example.com").get_json()["token"]
    monkeypatch.setattr(auth_handlers, "RENEW_AFTER_HOURS", -1)
    r = client.get("/api/account", headers=_bearer(token))
    assert r.headers.get(auth_handlers.RENEWED_HEADER)
    r = client.post("/api/account/sign-out-others", json={}, headers=_bearer(token))
    for new in filter(None, (r.headers.get(auth_handlers.RENEWED_HEADER), r.get_json()["token"])):
        assert client.get("/api/account", headers=_bearer(new)).status_code == 200


@pytest.mark.parametrize("listed, email, role", [("boss@example.com", "Boss@Example.com", "owner"),
                                                 ("", "boss@example.com", "user"), ("", "", "owner")])
def test_a_renewed_token_has_the_tier_of_today(client, brain_db, monkeypatch, listed, email, role):  # noqa: F811
    brain_db.sandy_users.insert_one({"_id": "u1", "email": email})
    monkeypatch.setattr(config, "SANDY_OWNER_EMAILS", listed)
    claims = {"role": "owner", "user_id": "u1", "gen": 0, "iat": 0}
    assert auth_handlers.verify_token(auth_handlers.renewed_token(claims))["role"] == role


def test_no_token_is_renewed_on_an_account_that_cannot_be_read(client, monkeypatch):
    from pymongo.errors import PyMongoError

    def down(uid):
        raise PyMongoError("down")
    monkeypatch.setattr(users_store, "get_user", down)
    # His token still stands; the next request renews it, on the tier the account has then.
    assert auth_handlers.renewed_token({"role": "owner", "user_id": "u1", "gen": 0, "iat": 0}) is None


def test_confirmation_mails_asked_at_once_stay_within_the_day_and_a_failed_one_is_given_back(brain_db, monkeypatch):  # noqa: F811
    brain_db.sandy_users.insert_one({"_id": "userA"})
    sent = []
    monkeypatch.setattr(mail, "ready", lambda: True)
    monkeypatch.setattr(mail, "answers", lambda: True)

    def fails(*a):
        raise OSError("down")
    monkeypatch.setattr(mail, "_post", fails)
    for i in range(mail.LINKS_A_DAY + 2):
        with pytest.raises(OSError):
            mail.ask_to_confirm("userA", f"f{i}@example.com")

    def slow(to, *a):
        time.sleep(0.05)
        sent.append(to)
    monkeypatch.setattr(mail, "_post", slow)

    def ask(i):
        try:
            return mail.ask_to_confirm("userA", f"a{i}@example.com")
        except ValueError as exc:
            return str(exc)
    with ThreadPoolExecutor(12) as pool:
        said = list(pool.map(ask, range(12)))
    assert len(sent) == mail.LINKS_A_DAY and said.count("too_many") + said.count("too_soon") == 12 - len(sent)


def test_a_token_of_no_signed_in_account_is_refused_on_every_route(client):
    """The guest role is gone: a token with another role, or with no account, opens nothing."""
    import jwt
    for claims in ({"role": "guest", "user_id": "u1"}, {"role": "admin", "user_id": "u1"}, {"role": "user"}):
        head = {"Authorization": "Bearer " + jwt.encode({**claims, "exp": time.time() + 600}, "x" * 32, "HS256")}
        for method, path in (("get", "/api/kinds"), ("get", "/api/layout"), ("get", "/api/devices"),
                             ("get", "/api/nodes"), ("get", "/api/photos"), ("get", "/api/photos/albums"),
                             ("get", "/api/weather"), ("get", "/api/daily-nudge"), ("post", "/api/push/register"),
                             ("post", "/api/agent"), ("post", "/api/agent/stream")):
            got = getattr(client, method)(path, headers=head, **({"json": {}} if method == "post" else {}))
            assert got.status_code == 401, (claims, path)

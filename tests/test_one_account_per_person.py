"""Signing up, a forgotten or changed password, and one account per person (`features/sign_ins.py`,
`features/email_codes.py`): mostly the ways someone would try to end up in another's account."""
from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import brain_db  # noqa: F401

from app import config
from app.api import auth_handlers, email_auth_api, social_auth_api
from app.brain import lang
from app.features import email_codes, push_tokens_store, sign_ins, users_store
from app.notify import mail

HIS = "him@example.com"
OLD, NEW = "correct horse", "battery staple"


class World:
    def __init__(self, client, db):
        self.client, self.db, self.sent, self.at = client, db, [], datetime.now(timezone.utc)

    def post(self, path, body, ip="1.1.1.1", token="", **headers):
        head = {"X-Forwarded-For": ip, **headers}
        if token:
            head["Authorization"] = f"Bearer {token}"
        return self.client.post(path, json=body, headers=head)

    def ask(self, email=HIS, why="forgot", **kw):
        return self.post("/api/auth/email/code", {"email": email, "why": why}, **kw)

    def code(self, email=HIS):
        return re.search(r"\b\d{8}\b", [body for to, _, body in self.sent if to == email][-1]).group()

    def confirm(self, code, password=NEW, email=HIS, **kw):
        return self.post("/api/auth/email/confirm", {"email": email, "code": code, "password": password}, **kw)

    def login(self, password, email=HIS, **kw):
        return self.post("/api/auth/email/login", {"email": email, "password": password}, **kw)

    def social(self, provider, sub, email=HIS, verified=True):
        self.claims = {"sub": sub, "email": email, "email_verified": verified}
        return self.post(f"/api/auth/{provider}", {"id_token": "t"}, **{"X-Lang": "en"})

    def alive(self, token):
        return self.client.get("/api/account", headers={"Authorization": f"Bearer {token}"}).status_code == 200

    def users(self):
        return self.db.sandy_users.count_documents({})


@pytest.fixture
def world(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    w = World(create_app(mongo_db=brain_db).test_client(), brain_db)
    users_store.init_users_store(brain_db)
    push_tokens_store.init_push_tokens_store(brain_db)
    monkeypatch.setattr(email_auth_api, "generate_password_hash", lambda p: "h:" + p)
    monkeypatch.setattr(email_auth_api, "check_password_hash", lambda h, p: h == "h:" + p)
    for pool in ("submit_soon", "submit_background"):
        monkeypatch.setattr(email_auth_api, pool, lambda fn, *a, _label="": fn(*a))
    monkeypatch.setattr(mail, "ready", lambda: True)
    monkeypatch.setattr(mail, "answers", lambda: True)
    monkeypatch.setattr(mail, "_post", lambda to, subject, body, html="": w.sent.append((to, subject, body)))
    monkeypatch.setattr(email_codes, "_now", lambda: w.at)
    monkeypatch.setattr(social_auth_api, "_expected_audience", lambda *a: "aud")
    monkeypatch.setattr(social_auth_api, "_verify_id_token", lambda *a, **kw: w.claims)
    return w


# ── signing up ───────────────────────────────────────────────────────────────

def test_no_account_opens_before_the_code_is_typed(world):
    r = world.ask(why="signup")
    assert r.status_code == 200 and r.get_json() == {"ok": True} and world.users() == 0
    assert world.login(NEW).status_code == 401
    r = world.confirm(world.code())
    assert r.status_code == 200 and world.alive(r.get_json()["token"])
    assert r.get_json()["consent_needed"] is True and r.get_json()["role"] == "user"
    row = world.db.sandy_users.find_one({})
    assert row["verified_email"] == HIS and world.login(NEW).status_code == 200


def test_a_code_works_once_and_not_after_its_time(world):
    world.ask(why="signup")
    code = world.code()
    assert world.confirm(code).status_code == 200
    assert world.confirm(code, "another one").get_json()["error"] == "wrong_code"
    world.at += timedelta(minutes=2)
    world.ask()
    late = world.code()
    world.at += email_codes.LIVES
    assert world.confirm(late).get_json()["error"] == "wrong_code"


def test_a_code_dies_after_a_few_wrong_guesses(world):
    world.ask(why="signup")
    code = world.code()
    wrong = "00000000" if code != "00000000" else "11111111"
    for i in range(email_codes.TRIES):
        assert world.confirm(wrong, ip=f"9.9.9.{i}").status_code == 400
    assert world.confirm(code).status_code == 400 and world.users() == 0


def test_guesses_at_once_are_no_more_than_one_after_another(world, monkeypatch):
    world.ask(why="signup")
    looked, lock, real = [], threading.Lock(), email_codes._hash

    def count(email, code):
        with lock:
            looked.append(code)
        return real(email, code)
    monkeypatch.setattr(email_codes, "_hash", count)
    row = email_codes.auth_store().find_one({"_id": f"code:{HIS}"})
    with ThreadPoolExecutor(8) as pool:
        assert not any(pool.map(lambda i: email_codes.take(HIS, f"{i:08d}"), range(12)))
    assert len(looked) == email_codes.TRIES and row["tries"] == 0


def test_one_address_runs_out_of_wrong_codes_whatever_the_account(world):
    limit = auth_handlers.EMAIL_LOGIN_LIMITS["email_code"]
    said = [world.confirm("1", email=f"a{i}@example.com").status_code for i in range(limit + 1)]
    assert said == [400] * limit + [429]


def test_the_code_is_kept_hashed_with_a_key(world):
    import hashlib
    world.ask(why="signup")
    code = world.code()
    kept = str(world.db.sandy_auth.find_one({"_id": f"code:{HIS}"}))
    assert code not in kept and hashlib.sha256(code.encode()).hexdigest() not in kept


def test_a_code_is_for_its_own_address(world):
    world.ask("me@example.com", why="signup")
    assert world.confirm(world.code("me@example.com"), email=HIS).status_code == 400


def test_a_stranger_who_asks_first_leaves_no_password_behind(world):
    """He asks for a code on someone's address; its owner types it. The password is the owner's."""
    world.post("/api/auth/email/code", {"email": HIS, "why": "signup", "password": "the stranger's"})
    assert world.confirm(world.code(), NEW).status_code == 200
    assert world.login("the stranger's").status_code == 401 and world.login(NEW).status_code == 200


def test_digits_typed_in_arabic_with_a_space_are_the_code(world):
    world.ask(why="signup")
    code = world.code().translate(str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩"))
    assert world.confirm(f"{code[:4]} {code[4:]}").status_code == 200


def test_a_short_password_does_not_cost_him_the_code(world):
    world.ask(why="signup")
    assert world.confirm(world.code(), "short").get_json()["error"] == "weak_password"
    assert world.confirm(world.code()).status_code == 200


@pytest.mark.parametrize("email", ["", "a@b", "x y@example.com", "a,b@example.com", "a@example.com\nBcc: c@d.ef",
                                   "a@b.c@d.ef", "<a@b.co>", "ه@example.com"])
def test_an_address_that_is_not_one_gets_nothing(world, email):
    assert world.ask(email, why="signup").status_code == 400 and not world.sent


# ── what asking gives away ───────────────────────────────────────────────────

def test_asking_never_says_whether_the_address_has_an_account(world):
    users_store.create_email_user(HIS, "h:" + OLD, verified=True)
    for why in ("forgot", "signup"):
        a, b = world.ask(HIS, why), world.ask("nobody@example.com", why)
        assert (a.status_code, a.get_json()) == (b.status_code, b.get_json()) == (200, {"ok": True})
    assert [to for to, _, _ in world.sent] == [HIS, "nobody@example.com"]   # forgot: his; signup: the new one
    a, b = world.confirm("1", email=HIS), world.confirm("1", email="nobody@example.com")
    assert (a.status_code, a.get_json()) == (b.status_code, b.get_json())


def test_a_sign_up_that_is_closed_says_the_same_for_an_account_that_exists(world, monkeypatch):
    users_store.create_email_user(HIS, "h:" + OLD, verified=True)
    monkeypatch.setattr(config, "SANDY_SIGNUP", "")
    a, b = world.ask(HIS, "signup"), world.ask("nobody@example.com", "signup")
    assert a.get_json() == b.get_json() and a.status_code == b.status_code == 403
    assert world.ask().status_code == 200 and world.confirm(world.code()).status_code == 200


def test_signing_in_hashes_a_password_whether_the_account_is_there_or_not(world, monkeypatch):
    asked = []
    monkeypatch.setattr(email_auth_api, "check_password_hash", lambda h, p: asked.append(h) or False)
    world.social("google", "g1")   # an account with no password
    for email in (HIS, "nobody@example.com"):
        assert world.login("x", email).status_code == 401
    assert len(asked) == 2 and all(asked)


def test_codes_are_limited_by_who_asks_and_by_address(world):
    assert [world.ask(f"a{i}@example.com").status_code for i in range(6)] == [200] * 5 + [429]
    said = [world.ask(ip=f"7.7.7.{i}").status_code for i in range(email_codes.A_DAY + 1)]
    assert said == [200] * email_codes.A_DAY + [429]


def test_a_second_code_right_away_is_not_mailed_and_a_later_one_replaces_the_first(world):
    world.ask(why="signup")
    first = world.code()
    world.ask(why="signup")
    assert len(world.sent) == 1
    world.at += timedelta(minutes=2)
    world.ask(why="signup")
    assert len(world.sent) == 2
    if world.code() != first:
        assert world.confirm(first).status_code == 400
    assert world.confirm(world.code()).status_code == 200


def test_a_code_that_did_not_leave_can_be_asked_for_again(world, monkeypatch):
    kept = mail._post

    def down(*a):
        raise OSError("down")
    monkeypatch.setattr(mail, "_post", down)
    assert world.ask(why="signup").status_code == 200
    monkeypatch.setattr(mail, "_post", kept)
    world.ask(why="signup")
    assert world.confirm(world.code()).status_code == 200


def test_with_no_mailbox_it_is_said(world, monkeypatch):
    monkeypatch.setattr(mail, "ready", lambda: False)
    r = world.ask(**{"X-Lang": "en"})
    assert r.status_code == 503 and "code" in r.get_json()["message"]


# ── a forgotten password, a changed one ──────────────────────────────────────

def test_a_forgotten_password_ends_every_session_and_phone(world):
    uid = users_store.create_email_user(HIS, "h:" + OLD, verified=True)["_id"]
    thief = world.login(OLD).get_json()["token"]
    push_tokens_store.register_token(uid, "thief's phone")
    world.ask()
    r = world.confirm(world.code())
    assert r.get_json()["user_id"] == uid and world.alive(r.get_json()["token"])
    assert not world.alive(thief) and world.login(OLD).status_code == 401
    assert push_tokens_store.tokens_for_user(uid) == []
    assert world.sent[-1][0] == HIS and world.sent[-1][1] == lang.PHRASES["password_mail_subject"]["ar"]


def test_changing_the_password_keeps_this_phone_alone(world):
    uid = users_store.create_email_user(HIS, "h:" + OLD, verified=True)["_id"]
    users_store.set_ai_consent(uid)
    mine, other = (world.login(OLD).get_json()["token"] for _ in range(2))
    for token in ("mine", "theirs"):
        push_tokens_store.register_token(uid, token)
    body = {"current": OLD, "password": NEW, "push_token": "mine"}
    r = world.post("/api/account/password", body, token=mine)
    assert r.status_code == 200 and world.alive(r.get_json()["token"])
    assert not world.alive(mine) and not world.alive(other)
    assert push_tokens_store.tokens_for_user(uid) == ["mine"]
    assert world.login(OLD).status_code == 401 and world.login(NEW).status_code == 200


def test_an_open_phone_is_no_place_to_guess_the_password(world):
    uid = users_store.create_email_user(HIS, "h:" + OLD)["_id"]
    users_store.set_ai_consent(uid)
    token = world.login(OLD).get_json()["token"]
    said = [world.post("/api/account/password", {"current": f"guess {i}", "password": NEW}, token=token).status_code
            for i in range(6)]
    assert said == [403] * 5 + [429]
    assert world.post("/api/account/password", {"current": OLD, "password": NEW}, token=token).status_code == 429
    assert world.alive(token) and world.login(OLD).status_code == 200


def test_an_account_without_a_password_is_given_none_by_an_open_phone(world):
    r = world.social("google", "g1").get_json()
    users_store.set_ai_consent(r["user_id"])
    got = world.post("/api/account/password", {"current": "", "password": NEW}, token=r["token"])
    assert got.status_code == 409 and world.login(NEW).status_code == 401
    head = {"Authorization": f"Bearer {r['token']}"}
    assert world.client.get("/api/account", headers=head).get_json()["has_password"] is False


def test_a_change_never_undoes_a_reset_that_came_first(world):
    uid = users_store.create_email_user(HIS, "h:" + OLD)["_id"]
    assert sign_ins.set_password(uid, "h:reset")
    assert sign_ins.set_password(uid, "h:thief", instead_of="h:" + OLD) is None
    assert world.login("reset").status_code == 200


# ── one account per person ───────────────────────────────────────────────────

@pytest.mark.parametrize("order", [("google", "apple", "email"), ("email", "google", "apple"),
                                   ("apple", "email", "google")])
def test_every_way_in_on_one_proved_address_opens_one_account(world, order):
    def enter(way):
        if way != "email":
            return world.social(way, f"{way}-1", HIS.upper() if way == "google" else HIS)
        world.ask(why="signup")
        return world.confirm(world.code())
    ids = [enter(way).get_json()["user_id"] for way in order]
    ids += [world.social("google", "google-1").get_json()["user_id"],
            world.social("apple", "apple-1", email="").get_json()["user_id"],
            world.login(NEW).get_json()["user_id"]]
    assert len(set(ids)) == 1 and world.users() == 1


def test_joining_needs_no_open_sign_up(world, monkeypatch):
    first = world.social("google", "g1").get_json()["user_id"]
    monkeypatch.setattr(config, "SANDY_SIGNUP", "")
    assert world.social("apple", "a1").get_json()["user_id"] == first
    assert world.social("apple", "a2", "new@example.com").status_code == 403


@pytest.mark.parametrize("provider", ["google", "apple"])
def test_an_address_the_provider_does_not_vouch_for_opens_nobodys_account(world, provider):
    his = users_store.create_email_user(HIS, "h:" + OLD, verified=True)["_id"]
    r = world.social(provider, "stranger", verified=False)
    assert r.get_json()["user_id"] != his
    # Nor does it stand in the way of whoever owns the address.
    stranger = world.db.sandy_users.find_one({"_id": r.get_json()["user_id"]})
    assert not stranger["email"] and "verified_email" not in stranger


def test_an_unproved_password_account_never_takes_a_google_sign_in(world):
    """Someone opened an account on his address before codes, and waits for him to sign in to it."""
    trap = users_store.create_email_user(HIS, "h:" + OLD)["_id"]
    waiting = world.login(OLD).get_json()["token"]
    push_tokens_store.register_token(trap, "stranger's phone")
    users_store.set_notify_email(trap, {"address": "stranger@example.com", "confirmed": True})
    r = world.social("google", "g1")
    assert r.status_code == 409 and "Forgot password" in r.get_json()["message"] and world.users() == 1
    # He proves the address: the account is his alone, and Google opens it from then on.
    world.ask()
    assert world.confirm(world.code()).get_json()["user_id"] == trap
    assert not world.alive(waiting) and world.login(OLD).status_code == 401
    assert push_tokens_store.tokens_for_user(trap) == [] and not users_store.get_notify_email(trap)
    assert world.social("google", "g1").get_json()["user_id"] == trap


def test_an_older_google_account_is_joined_only_after_google_vouches_again(world):
    old = users_store.upsert_from_oauth("google", "g1", email=HIS)["_id"]
    r = world.social("apple", "a1")
    assert r.status_code == 409 and "Google" in r.get_json()["message"]
    world.ask()
    assert world.confirm(world.code()).status_code == 409 and world.users() == 1
    assert world.social("google", "g1").get_json()["user_id"] == old
    assert world.social("apple", "a1").get_json()["user_id"] == old


def test_an_address_given_to_someone_else_at_google_does_not_bring_the_account_with_it(world):
    world.social("google", "g1")
    r = world.social("google", "g2")
    assert r.status_code == 409 and r.get_json()["error"] == "account_elsewhere" and world.users() == 1


def test_accounts_that_were_apart_stay_as_they_were(world):
    password = users_store.create_email_user(HIS, "h:" + OLD)["_id"]
    google = users_store.upsert_from_oauth("google", "g1", email=HIS)["_id"]
    apple = users_store.upsert_from_oauth("apple", "a1", email=HIS)["_id"]
    assert world.social("google", "g1").get_json()["user_id"] == google
    assert world.social("apple", "a1").get_json()["user_id"] == apple
    assert world.login(OLD).get_json()["user_id"] == password
    world.ask()
    assert world.confirm(world.code()).get_json()["user_id"] == password
    held = [u["_id"] for u in world.db.sandy_users.find({"verified_email": HIS})]
    assert held == [google]


def test_the_owners_tier_is_not_bought_with_a_password(world, monkeypatch):
    monkeypatch.setattr(config, "SANDY_OWNER_EMAILS", HIS)
    owner = world.social("google", "g1").get_json()
    assert owner["role"] == "owner"
    world.ask()
    r = world.confirm(world.code()).get_json()
    assert r["user_id"] == owner["user_id"] and r["role"] == "user"
    assert world.social("google", "g1").get_json()["role"] == "owner"


def test_first_sign_ins_that_race_end_in_one_account(world, monkeypatch):
    """Apple's took the address between Google's look and its write."""
    real, raced = users_store.upsert_from_oauth, []

    def late(provider, sub, **kw):
        if not raced:
            raced.append(real("apple", "a1", email=HIS, verified=True))
        return real(provider, sub, **kw)
    monkeypatch.setattr(users_store, "upsert_from_oauth", late)
    assert world.social("google", "g1").get_json()["user_id"] == raced[0]["_id"] and world.users() == 1


def test_the_accounts_that_share_an_address_are_counted_and_nothing_is_written(world):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import split_accounts
    users_store.create_email_user(HIS, "h")
    google = users_store.upsert_from_oauth("google", "g1", email=HIS.upper())["_id"]
    users_store.upsert_from_oauth("google", "g2", email="alone@example.com")
    world.db.sandy_nodes.insert_one({"_id": "n", "user_id": google})
    before = list(world.db.sandy_users.find({}))
    found = split_accounts.shared(world.db)
    assert list(found) == [HIS] and [u["robots"] for u in found[HIS]] == [1, 0]
    assert HIS not in split_accounts._hidden(HIS) and list(world.db.sandy_users.find({})) == before


def test_a_mail_server_that_lets_nobody_in_is_said_and_costs_no_code(world, monkeypatch):
    monkeypatch.setattr(mail, "answers", lambda: False)
    for email in (HIS, "nobody@example.com"):       # the same for any address: it tells nothing of his
        r = world.ask(email=email)
        assert (r.status_code, r.get_json()["error"]) == (503, "code_unavailable")
    assert not world.sent and not world.db.sandy_auth.count_documents({"_id": {"$regex": "^codes:"}})


def test_the_mail_server_is_asked_once_a_minute(monkeypatch):
    asked = []

    class Server:
        def __init__(self, *a, **k):
            asked.append(1)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def starttls(self, **k):
            pass

        def login(self, *a):
            if len(asked) == 1:
                raise mail.smtplib.SMTPAuthenticationError(535, b"no")
    monkeypatch.setattr(mail, "_within", lambda smtp: Server)
    monkeypatch.setattr(mail, "_answered_at", None)
    assert [mail.answers() for _ in range(4)] == [False, True, True, True] and len(asked) == 2

"""Email/password auth; mints the same app JWT as social sign-in (``role="user"``).

  POST /api/auth/email/code      {email, why: signup | forgot} -> {ok}: a one-time code mailed to it
  POST /api/auth/email/confirm   {email, code, password}: signed in, on that password
  POST /api/auth/email/login     {email, password}: signed in
  POST /api/account/password     {current, password, push_token?} -> {ok, token}, signed in

Signed in is {token, user_id, role, onboarding_done, consent_needed}. No account opens before the
code mailed to its address is typed. A new account and a forgotten password are the same two
steps, so asking never says whether the address has an account.
"""

from __future__ import annotations

import logging
import secrets
import threading
import time
from contextlib import contextmanager

from flask import jsonify, request
from pymongo.errors import PyMongoError
from werkzeug.security import generate_password_hash, check_password_hash

from app.api.auth_handlers import (
    auth_refused,
    check_rate_limit,
    give_back,
    make_token,
    may_sign_up,
    require_tenant,
    signed_in,
    take_try,
)
from app.brain import lang
from app.features import email_codes, sign_ins, users_store
from app.utils.thread_pool import submit_background, submit_soon

logger = logging.getLogger(__name__)

_MIN_PASSWORD, _MAX_PASSWORD = 8, 1024
# One password hash holds about 32 MB while it runs and the server has 512 in all: this many at
# once, the others wait their turn this long.
HASHES_AT_ONCE = 2
HASH_WAIT_S = 5.0
_hashes = threading.BoundedSemaphore(HASHES_AT_ONCE)
# Nobody's password: an address with no account takes as long to refuse as one with.
_NOBODY = generate_password_hash(secrets.token_urlsafe(16))


@contextmanager
def _hash_place():
    """Yields whether a place to hash in was free in time."""
    got = _hashes.acquire(timeout=HASH_WAIT_S)
    try:
        yield got
    finally:
        if got:
            _hashes.release()


def _client_ip() -> str:
    """The connecting address: the LAST X-Forwarded-For entry (Heroku appends it; earlier ones are client-supplied)."""
    forwarded = [h.strip() for h in
                 request.headers.get("X-Forwarded-For", "").split(",") if h.strip()]
    return forwarded[-1] if forwarded else (request.remote_addr or "unknown")


def _refused_password(password: str):
    """The refusal of a password that may not be kept, or None."""
    if len(password) < _MIN_PASSWORD:
        return auth_refused("weak_password", 400, "weak_password")
    if len(password) > _MAX_PASSWORD:
        return auth_refused("long_password", 400, "long_password")
    return None


def _too_many():
    return auth_refused("too_many_attempts", 429, "too_many_attempts")


def _busy():
    return auth_refused("busy", 429, "sign_in_busy")


def _mail_code(email: str, why: str, language: str) -> None:
    """In the background, so how long the answer took says nothing about the address either."""
    if why == "signup" or sign_ins.known(email):
        email_codes.send(email, language)


def _asked_email() -> tuple:
    body = request.get_json(silent=True)
    body = body if isinstance(body, dict) else {}
    return body, str(body.get("email") or "").strip().lower()


def _result_for(user):
    """Never the owner tier: nothing here proves the email belongs to the caller."""
    return signed_in(user, "user")


def register_email_auth_api(app):
    @app.route("/api/auth/email/code", methods=["POST"])
    def api_email_code():
        body, email = _asked_email()
        why = str(body.get("why") or "")
        if why not in ("signup", "forgot"):
            return jsonify({"error": "invalid_request"}), 400
        if not check_rate_limit(_client_ip(), scope="email_code_ask")[0]:
            return _too_many()
        if not email_codes.good_address(email):
            return auth_refused("invalid_email", 400, "bad_email")
        if why == "signup" and not may_sign_up(email):
            return auth_refused("signup_closed", 403, "signup_closed")
        try:
            if not (email_codes.ready() and email_codes.can_leave()):
                return auth_refused("code_unavailable", 503, "code_unavailable")
            if not email_codes.may_ask(email):
                return auth_refused("codes_too_many", 429, "codes_too_many")
        except PyMongoError:
            logger.warning("[auth] a code was not asked for: the database did not answer")
            return auth_refused("code_unavailable", 503, "code_unavailable")
        language = str(request.headers.get("X-Lang") or "").strip().lower()[:2]
        submit_soon(_mail_code, email, why, language, _label="email_code")
        return jsonify({"ok": True}), 200

    @app.route("/api/auth/email/confirm", methods=["POST"])
    def api_email_confirm():
        body, email = _asked_email()
        password = str(body.get("password") or "")
        # Before the code is looked at: a password to be typed again does not cost him the code.
        refused = _refused_password(password)
        if refused:
            return refused
        limits = ((_client_ip(), "email_code"),)
        if not take_try(limits):
            return _too_many()
        with _hash_place() as free:
            if not free:
                give_back(limits)
                return _busy()
            hashed = generate_password_hash(password)
        try:
            if not (email_codes.ready() and email_codes.good_address(email)
                    and email_codes.take(email, str(body.get("code") or ""))):
                return auth_refused("wrong_code", 400, "wrong_code")
            give_back(limits)
            user = sign_ins.password_by_mail(email, hashed, may_open=may_sign_up(email))
        except sign_ins.Elsewhere as exc:
            return auth_refused("account_elsewhere", 409, str(exc))
        except PyMongoError:
            logger.warning("[auth] a password was not saved: the database did not answer")
            return auth_refused("auth_unavailable", 503, "code_unavailable")
        if not user:
            if not may_sign_up(email):
                return auth_refused("signup_closed", 403, "signup_closed")
            return auth_refused("auth_unavailable", 503, "code_unavailable")
        if user.get(users_store.TOKEN_GEN_FIELD):
            submit_background(email_codes.tell_password_changed, email, lang.for_user(user["_id"]),
                              _label="password_notice")
        return _result_for(user)

    @app.route("/api/auth/email/login", methods=["POST"])
    def api_email_login():
        body, email = _asked_email()
        password = str(body.get("password") or "")

        # Failures only, per address, per (email, address) and per email alone, checked before any
        # password. Guesses at one email from everywhere close its password for the window, the right
        # one too; the mailed code still lets the owner in.
        ip = _client_ip()
        limits = ((ip, "email_login"), (f"{email or 'unknown'}|{ip}", "email_login_pair"),
                  (email or "unknown", "email_login_acct"))
        if not take_try(limits):
            return jsonify({"error": "too_many_attempts"}), 429

        user = users_store.get_email_user(email) or {}
        with _hash_place() as free:
            if not free:
                give_back(limits)
                return _busy()
            right = check_password_hash(user.get("password_hash") or _NOBODY, password)
        if not right:
            # نفس الردّ للإيميل الغلط والباسوورد الغلط (ما نكشف وجود الحساب).
            return jsonify({"error": "invalid_credentials"}), 401
        give_back(limits)
        return _result_for(user)

    @app.route("/api/account/password", methods=["POST"])
    @require_tenant
    def api_account_password(claims):
        """A new password for an account that has one; every session but this one ends."""
        body, _ = _asked_email()
        uid, password = str(claims.get("user_id") or ""), str(body.get("password") or "")
        kept = (users_store.get_user(uid) or {}).get("password_hash")
        if not kept:
            return auth_refused("no_password", 409, "no_password")
        refused = _refused_password(password)
        if refused:
            return refused
        # A phone left open must not be a place to guess the password in.
        limits = ((uid, "password_change"),)
        if not take_try(limits):
            return _too_many()
        with _hash_place() as free:
            if not free:
                give_back(limits)
                return _busy()
            right = check_password_hash(kept, str(body.get("current") or ""))
            hashed = generate_password_hash(password) if right else ""
        if not right:
            # 403, not 401: the app reads 401 as the end of its session.
            return auth_refused("wrong_password", 403, "wrong_password")
        give_back(limits)
        try:
            user = sign_ins.set_password(uid, hashed, str(body.get("push_token") or "").strip(), instead_of=kept)
        except PyMongoError:
            user = None
        if not user:
            return auth_refused("not_saved", 503, "password_not_saved")
        # The token he came with is one of the dead now: never renewed after this answer.
        claims.update(gen=int(user[users_store.TOKEN_GEN_FIELD]), iat=time.time())
        submit_background(email_codes.tell_password_changed, str(user.get(users_store.VERIFIED_FIELD) or ""),
                          lang.for_user(uid), _label="password_notice")
        return jsonify({"ok": True, "token": make_token(str(claims.get("role")), user_id=uid,
                                                        gen=claims["gen"])}), 200

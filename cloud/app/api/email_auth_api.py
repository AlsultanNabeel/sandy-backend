"""Email/password auth; mints the same app JWT as social sign-in (``role="user"``).

  POST /api/auth/email/register  {email, password} -> {token, user_id, role, onboarding_done, consent_needed}
  POST /api/auth/email/login     {email, password} -> {token, user_id, role, onboarding_done, consent_needed}
"""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager

from flask import jsonify, request
from werkzeug.security import generate_password_hash, check_password_hash

from app.api.auth_handlers import (
    auth_refused,
    check_rate_limit,
    give_back,
    make_token,
    may_sign_up,
    take_try,
)
from app.features import users_store

# تحقّق شكلي بسيط.
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MIN_PASSWORD = 8
# One password hash holds about 32 MB while it runs and the server has 512 in all: this many at
# once, the others wait their turn this long.
HASHES_AT_ONCE = 2
HASH_WAIT_S = 5.0
_hashes = threading.BoundedSemaphore(HASHES_AT_ONCE)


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


def _rate_blocked(*checks) -> bool:
    """True لو أي (key, scope) تجاوز الحدّ — بالأيبي (حشو اعتماد) وبالإيميل (تخمين موجّه)."""
    for key, scope in checks:
        allowed, _ = check_rate_limit(key, scope=scope)
        if not allowed:
            return True
    return False


def _result_for(user):
    """يصكّ توكن التطبيق ويرجّع نفس شكل ردّ المصادقة الاجتماعية."""
    user_id = user.get("_id")
    # Never the owner tier: nothing here proves the email belongs to the caller.
    role = "user"
    try:
        token = make_token(role, user_id=user_id, gen=user.get(users_store.TOKEN_GEN_FIELD) or 0)
    except RuntimeError:
        return jsonify({"error": "auth_unavailable"}), 503
    onboarding = user.get("onboarding") or {}
    return jsonify({
        "token": token,
        "user_id": user_id,
        "role": role,
        "onboarding_done": bool(onboarding.get("done", False)),
        "consent_needed": users_store.needs_ai_consent(user),
    }), 200


def register_email_auth_api(app):
    @app.route("/api/auth/email/register", methods=["POST"])
    def api_email_register():
        if _rate_blocked((_client_ip(), "email_register")):
            return jsonify({"error": "too_many_attempts"}), 429
        body = request.get_json(silent=True) or {}
        email = str(body.get("email") or "").strip().lower()
        password = str(body.get("password") or "")

        if not _EMAIL_RE.match(email):
            return jsonify({"error": "invalid_email"}), 400
        if len(password) < _MIN_PASSWORD:
            return jsonify({"error": "weak_password"}), 400
        if users_store.get_email_user(email):
            return jsonify({"error": "email_taken"}), 409
        if not may_sign_up(email):
            return auth_refused("signup_closed", 403, "signup_closed")

        with _hash_place() as free:
            if not free:
                return auth_refused("busy", 429, "sign_in_busy")
            hashed = generate_password_hash(password)
        user = users_store.create_email_user(email, hashed)
        if not user:
            return jsonify({"error": "auth_unavailable"}), 503
        return _result_for(user)

    @app.route("/api/auth/email/login", methods=["POST"])
    def api_email_login():
        body = request.get_json(silent=True) or {}
        email = str(body.get("email") or "").strip().lower()
        password = str(body.get("password") or "")

        # Failures only, per address, per (email, address) and per email alone, checked
        # before any password: a stranger's guesses never keep the owner out.
        ip = _client_ip()
        limits = ((ip, "email_login"), (f"{email or 'unknown'}|{ip}", "email_login_pair"),
                  (email or "unknown", "email_login_acct"))
        if not take_try(limits):
            return jsonify({"error": "too_many_attempts"}), 429

        user, right = users_store.get_email_user(email), False
        if user:
            with _hash_place() as free:
                if not free:
                    give_back(limits)
                    return auth_refused("busy", 429, "sign_in_busy")
                right = check_password_hash(user.get("password_hash") or "", password)
        if not right:
            # نفس الردّ للإيميل الغلط والباسوورد الغلط (ما نكشف وجود الحساب).
            return jsonify({"error": "invalid_credentials"}), 401
        give_back(limits)
        return _result_for(user)

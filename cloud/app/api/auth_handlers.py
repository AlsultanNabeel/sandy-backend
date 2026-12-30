"""App auth: JWT issue/verify, route decorators, and login rate limiting.

``JWT_SECRET`` has no default: an empty secret would let anyone forge tokens.
Rate limits live in Mongo with an in-process fallback during a DB outage.
"""
from __future__ import annotations

import functools
import logging
import os
import threading
import time
import uuid
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Optional, Tuple

import jwt
from flask import jsonify, make_response, request
from pymongo.errors import PyMongoError

from app.utils import request_cache

logger = logging.getLogger(__name__)

_JWT_ALGO = "HS256"
AUTH_TOKEN_HOURS = 24 * 7    # any signed-in user
ROLES = ("owner", "user")  # a token of any other is refused
# A signed-in token this old comes back renewed (`RENEWED_HEADER`), so a session in use
# never reaches its end; one left unused for AUTH_TOKEN_HOURS does.
RENEW_AFTER_HOURS = 24
RENEWED_HEADER = "X-Sandy-Token"
# His dialect, on every signed-in answer: one changed on a call, in the chat or on another phone
# reaches the app's own words with the next thing it asks for.
DIALECT_HEADER = "X-Sandy-Dialect"
_RATE_WINDOW = 900            # 15 minutes
_RATE_MAX = 5                 # max login attempts per window

# In-process fallback when Mongo is unavailable.
_ip_hits: dict[str, deque] = {}
_ip_hits_lock = threading.Lock()


def _memory_rate_check(ip: str, scope: str = "login") -> Tuple[bool, int]:
    now = time.monotonic()
    cutoff = now - _RATE_WINDOW
    key = f"{scope}:{ip}"
    with _ip_hits_lock:
        dq = _ip_hits.setdefault(key, deque())
        while dq and dq[0] <= cutoff:
            dq.popleft()
        if len(dq) >= _RATE_MAX:
            return False, 0
        dq.append(now)
        return True, max(0, _RATE_MAX - len(dq))


def server_secret() -> str:
    secret = os.getenv("JWT_SECRET", "")
    if not secret:
        raise RuntimeError("JWT_SECRET is not set; refusing to issue or verify tokens")
    return secret


def _listed(email: str, addresses: str) -> bool:
    """Whether ``email`` is one of the comma-separated ``addresses``, whatever its case."""
    email = (email or "").strip().lower()
    return bool(email) and email in {a.strip().lower() for a in addresses.split(",")}


def role_for_email(email: str) -> str:
    """``owner`` for addresses in SANDY_OWNER_EMAILS (comma-separated, case-insensitive), else ``user``."""
    from app.config import SANDY_OWNER_EMAILS
    return "owner" if _listed(email, SANDY_OWNER_EMAILS) else "user"


def may_sign_up(email: str) -> bool:
    """Whether a new account may open on this address (`SANDY_SIGNUP`): what one account may
    store and spend is the whole server's, so who has one is the owner's to say."""
    from app.config import SANDY_OWNER_EMAILS, SANDY_SIGNUP
    return SANDY_SIGNUP.strip().lower() == "open" or _listed(email, f"{SANDY_SIGNUP},{SANDY_OWNER_EMAILS}")


def auth_refused(code: str, status: int, phrase: str):
    """A sign-in route's refusal with its sentence, in the language the app says."""
    from app.brain import lang
    with lang.using(str(request.headers.get("X-Lang") or "").strip().lower()[:2]):
        return jsonify({"error": code, "message": lang.say(phrase)}), status


def make_token(role: str, user_id: Optional[str] = None, gen: int = 0) -> str:
    """``gen`` is the account's token generation (`users_store.token_generation`)."""
    payload = {
        "role": role,
        "exp": datetime.now(timezone.utc) + timedelta(hours=AUTH_TOKEN_HOURS),
        "iat": datetime.now(timezone.utc),
        "jti": str(uuid.uuid4()),
    }
    if user_id:
        payload["user_id"] = str(user_id)
        payload["gen"] = int(gen)
    return jwt.encode(payload, server_secret(), algorithm=_JWT_ALGO)


# A signed-in token is honoured only while its account exists on the same generation, read with
# the account's own row, which every request reads once anyway. An account that cannot be read is
# asked again later (503), never let in on trust and never signed out.
def account_allows(claims: dict) -> bool:
    """False when a token is not a signed-in account's, or the account is gone or moved to
    another generation. Raises `AccountUnreadable` when that cannot be known."""
    user_id = claims.get("user_id")
    if claims.get("role") not in ROLES or not user_id:
        return False
    from app.features import users_store
    user = users_store.account_row(str(user_id))
    return bool(user) and int(user.get(users_store.TOKEN_GEN_FIELD) or 0) == int(claims.get("gen") or 0)


def _role_now(claims: dict) -> str:
    """The token's role as it stands today: an owner whose address left the list is a user."""
    role = str(claims.get("role"))
    if role != "owner":
        return role
    from app.features import users_store
    email = (users_store.get_user(str(claims.get("user_id"))) or {}).get("email")
    return role_for_email(email) if email else role


def renewed_token(claims: dict) -> Optional[str]:
    """A new token for a signed-in account whose token is RENEW_AFTER_HOURS old, on the
    same generation. None for a fresh token, or an account that cannot be read now (the next
    request renews it); a revoked, orphaned or expired one
    never gets here (`require_auth` refused it)."""
    if time.time() - float(claims.get("iat") or 0) < RENEW_AFTER_HOURS * 3600:
        return None
    try:
        return make_token(_role_now(claims), user_id=str(claims["user_id"]),
                          gen=int(claims.get("gen") or 0))
    except (RuntimeError, PyMongoError):
        return None


def signed_in(user: dict, role: str):
    """What every sign-in answers: our token, and which first screens the app still has to show."""
    from app.features import users_store
    try:
        token = make_token(role, user_id=user.get("_id"), gen=user.get(users_store.TOKEN_GEN_FIELD) or 0)
    except RuntimeError:
        logger.error("[auth] cannot mint token: JWT_SECRET unset")
        return jsonify({"error": "auth_unavailable"}), 503
    return jsonify({
        "token": token,
        "user_id": user.get("_id"),
        "role": role,
        "onboarding_done": bool((user.get("onboarding") or {}).get("done", False)),
        "consent_needed": users_store.needs_ai_consent(user),
    }), 200


def verify_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, server_secret(), algorithms=[_JWT_ALGO])
    except jwt.ExpiredSignatureError:
        return None
    except jwt.InvalidTokenError:
        return None
    except RuntimeError:
        return None


def _claims_from_request() -> Optional[dict]:
    """Verified claims from the Authorization header."""
    auth_header = request.headers.get("Authorization", "")
    token_str = auth_header.removeprefix("Bearer ").strip()
    if not token_str:
        return None
    return verify_token(token_str)


# What an account that has not agreed to the AI services may still reach: the consent screen
# itself and what the app does around it (its features, push, the subscription, leaving or
# erasing the account). Everything else answers 403 `consent_needed`, so no surface (Siri, the
# share sheet, an old build) sends his words to a model before his yes (App Store 5.1.2(i)).
CONSENT_FREE = frozenset({
    ("GET", "/api/onboarding"), ("POST", "/api/consent"),
    ("GET", "/api/features"), ("GET", "/api/subscription"),
    ("GET", "/api/notification-settings"),
    ("POST", "/api/push/register"), ("POST", "/api/push/unregister"),
    ("GET", "/api/account"), ("DELETE", "/api/account"), ("POST", "/api/account/reset"),
    ("POST", "/api/account/sign-out-others"),
})


def consent_missing(uid: str) -> bool:
    """True for an account whose row says it has not agreed; every request and the app's call
    ask here. A row that cannot be read raises `AccountUnreadable`, as the generation check does:
    asked again later, neither sent on without his yes nor back to the consent screen."""
    from app.features import users_store
    user = users_store.account_row(uid)
    return user is not None and users_store.needs_ai_consent(user)


def _waits_for_consent(uid: str) -> bool:
    rule = request.url_rule.rule if request.url_rule else ""
    return (request.method, rule) not in CONSENT_FREE and consent_missing(uid)


def _consent_refused(uid: str):
    """403 with the line to show: Siri, the share sheet and an app from before the consent
    screen have no screen of their own for it, and show any refusal's `message`."""
    from app.brain import lang
    asked = str(request.headers.get("X-Lang") or "").strip().lower()[:2]
    with lang.using(asked or lang.for_user(uid), uid):
        return jsonify({"error": "consent_needed", "message": lang.say("consent_needed")}), 403


def require_auth(view):
    """401 unless a valid token is present; passes the claims as ``claims=``. A token due
    for renewal gets its successor in the ``RENEWED_HEADER`` of the response, and every
    answer says his dialect (``DIALECT_HEADER``)."""

    @functools.wraps(view)
    def _wrapped(*args, **kwargs):
        # The account's row is read once for the whole request (`utils/request_cache`).
        with request_cache.scope():
            claims = _claims_from_request()
            if not claims or not account_allows(claims):
                return jsonify({"error": "unauthorized"}), 401
            if request.headers.get("X-Timezone"):
                # The phone says where it is on every call; kept only when it changed.
                from app.utils.time import note_zone
                note_zone(claims.get("user_id"), request.headers["X-Timezone"])
            from app.brain import lang
            from app.brain.persona import dialect_read
            uid = str(claims["user_id"])
            if _waits_for_consent(uid):
                return _consent_refused(uid)
            if request.headers.get("X-Lang"):
                # The app's language setting (the phone's at first); kept only when it changed.
                lang.note(uid, request.headers["X-Lang"])
            # A route's own message is in the user's language; a chat reply sets its message's.
            with lang.speaking_to(uid):
                response = view(*args, claims=claims, **kwargs)
            response = make_response(response)
            # Read after the view, which may have changed it; one that could not be read says nothing.
            dialect = dialect_read(uid)
            if dialect:
                response.headers[DIALECT_HEADER] = dialect
            renewed = renewed_token(claims)
            if renewed is not None:
                response.headers[RENEWED_HEADER] = renewed
            return response

    return _wrapped


def require_tenant(view):
    """Auth for a mutating endpoint: 401 without a token, then runs in the caller's tenant context."""

    @functools.wraps(view)
    def _inner(*args, claims, **kwargs):
        from app.utils.user_profiles import (
            active_user_profile_context,
            build_user_profile,
        )
        with active_user_profile_context(build_user_profile(claims)):
            return view(*args, claims=claims, **kwargs)

    return require_auth(_inner)


# Login rate-limit state: sandy_auth, TTL-indexed on expire_at.
_AUTH_COLL = "sandy_auth"
_auth_index_ready = False


def auth_store():
    """`sandy_auth`: the tries counted here and the one-time codes (`features/email_codes.py`)."""
    global _auth_index_ready
    try:
        from app.db import get_db
        mongo_db = get_db()
        if mongo_db is None:
            return None
        coll = mongo_db[_AUTH_COLL]
        if not _auth_index_ready:
            try:
                coll.create_index("expire_at", expireAfterSeconds=0, background=True)
            except Exception:
                logger.debug("ignoring non-critical error", exc_info=True)
            _auth_index_ready = True
        return coll
    except Exception:
        return None


# Email sign-in counts failures only, so signing in rightly never uses the limit up: per
# address, per (email, address), and per email alone with a higher ceiling, so neither a
# stranger's guesses keep the owner out nor a new address per guess guesses without end.
EMAIL_LOGIN_LIMITS = {"email_login": 20, "email_login_pair": 5, "email_login_acct": 20,
                      # Wrong codes from one address; wrong current passwords on one account.
                      "email_code": 20, "password_change": 5}


def _memory_failures(key: str, add: int) -> int:
    now = time.monotonic()
    with _ip_hits_lock:
        dq = _ip_hits.setdefault(f"fail:{key}", deque())
        while dq and dq[0] <= now - _RATE_WINDOW:
            dq.popleft()
        if add > 0:
            dq.append(now)
        elif add and dq:
            dq.pop()
        return len(dq)


def _failures(key: str, add: int) -> int:
    """Failures of ``key`` in the window, after adding ``add`` (1, or -1 for one taken back)."""
    coll = auth_store()
    if coll is None:
        logger.warning("[auth] Mongo unavailable; using in-memory failure count")
        return _memory_failures(key, add)
    try:
        if not add:
            return int((coll.find_one({"_id": f"fail:{key}"}) or {}).get("count", 0))
        from pymongo import ReturnDocument
        now = datetime.now(timezone.utc)
        doc = coll.find_one_and_update(
            {"_id": f"fail:{key}"},
            {"$inc": {"count": add},
             "$setOnInsert": {"expire_at": now + timedelta(seconds=_RATE_WINDOW)}},
            upsert=add > 0,
            return_document=ReturnDocument.AFTER,
        )
        return int((doc or {}).get("count", 0))
    except PyMongoError as exc:
        logger.warning("[auth] Mongo unavailable; using in-memory failure count (%s)", exc)
        return _memory_failures(key, add)


def take_try(checks) -> bool:
    """A try counted on every ``(key, scope)`` before the password is looked at, so many at once
    pass no limit that one after another would not; False, with nothing counted, when a scope has
    used up its failures in this window."""
    if any(_failures(f"{scope}:{key}", add=0) >= EMAIL_LOGIN_LIMITS[scope] for key, scope in checks):
        return False
    counts = [_failures(f"{scope}:{key}", add=1) > EMAIL_LOGIN_LIMITS[scope] for key, scope in checks]
    if any(counts):
        give_back(checks)
        return False
    return True


def give_back(checks) -> None:
    """The try was no failure (the right password, or a password never looked at)."""
    for key, scope in checks:
        _failures(f"{scope}:{key}", add=-1)


def check_rate_limit(ip: str, scope: str = "login") -> Tuple[bool, int]:
    """(allowed, attempts_remaining); ``scope`` keeps limiters independent."""
    coll = auth_store()
    if coll is None:
        logger.warning(
            "[auth] Mongo unavailable; using in-memory rate limit fallback"
        )
        return _memory_rate_check(ip, scope)
    try:
        from pymongo import ReturnDocument
        now = datetime.now(timezone.utc)
        doc = coll.find_one_and_update(
            {"_id": f"rate:{scope}:{ip}"},
            {
                "$inc": {"count": 1},
                "$setOnInsert": {"expire_at": now + timedelta(seconds=_RATE_WINDOW)},
            },
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        count = (doc or {}).get("count", 1)
        return count <= _RATE_MAX, max(0, _RATE_MAX - count)
    except Exception as exc:
        logger.warning(
            "[auth] Mongo unavailable; using in-memory rate limit fallback (%s)",
            exc,
        )
        return _memory_rate_check(ip, scope)



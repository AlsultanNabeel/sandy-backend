"""User accounts (sandy_users): identity, onboarding profile, persona, subscription.

{_id: user_id, provider, provider_sub, logins, verified_email, email, name, picture, locale,
 onboarding: {done, preferred_name, interests, notes, nudge_answers, nudge_skipped},
 persona: {dialect, custom_instructions}, subscription: {status, plan,
 trial_ends_at, current_period_end, source}, ai_consent: {version, at},
 created_at, last_seen_at}
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.db import configure, get_db
from app.utils import request_cache
from app.utils.time import as_utc

logger = logging.getLogger(__name__)

_COLL = "sandy_users"

# The other ways into the account beside the one it opened with (`provider`, `provider_sub`):
# {google: <sub>, apple: <sub>, email: <address>}, at most one of each.
LOGINS_FIELD = "logins"
# The address its owner proved is his: a provider said so, or he typed the code mailed to it.
VERIFIED_FIELD = "verified_email"


def init_users_store(mongo_db) -> None:
    configure(mongo_db)
    if mongo_db is None:
        return
    try:
        mongo_db[_COLL].create_index(
            [("provider", 1), ("provider_sub", 1)], unique=True, background=True
        )
        mongo_db[_COLL].create_index([("email", 1)], background=True)
        # One account a sign-in, and one a confirmed address (`features/sign_ins.py`).
        for provider in ("google", "apple", "email"):
            mongo_db[_COLL].create_index(f"logins.{provider}", unique=True, sparse=True, background=True)
        mongo_db[_COLL].create_index(VERIFIED_FIELD, unique=True, sparse=True, background=True)
        # A confirmation link, opened signed out (`user_by_notify_token`); few rows hold one.
        mongo_db[_COLL].create_index("notify_email.token", sparse=True, background=True)
        logger.info("[UsersStore] ready")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[UsersStore] index skipped: {e}")


def is_available() -> bool:
    return get_db() is not None


def _bump(user_id: str, collection: str = "sandy_users") -> None:
    """Mark this tenant's cached persona stale (this module writes on the raw collection)."""
    try:
        from app.utils.tenant_version import bump_for

        bump_for(str(user_id or ""), collection=collection)
    except Exception:  # noqa: BLE001 — a stale cache must not fail the write
        logger.debug("[users_store] version bump skipped", exc_info=True)


def _profile_changed(user_id: str) -> None:
    """The name, the get-to-know-you answers or the persona changed: the voice
    instruction carries them, so none built before this may stand in for a new one."""
    from app.utils.tenant_version import mark_corrected

    mark_corrected(str(user_id or ""))


class _Users:
    """`sandy_users`, whose every write forgets what the request kept of it
    (`utils/request_cache`), so a read after a write in the same request sees the write."""

    __slots__ = ("_raw",)
    _WRITES = ("insert_one", "update_one", "update_many", "replace_one", "delete_one",
               "delete_many", "find_one_and_update", "find_one_and_replace",
               "find_one_and_delete", "bulk_write")

    def __init__(self, raw: Any) -> None:
        self._raw = raw

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._raw, name)
        if name not in self._WRITES:
            return attr

        def write(*args: Any, **kwargs: Any) -> Any:
            request_cache.forget()
            try:
                return attr(*args, **kwargs)
            finally:
                # After the write too: a read racing it could have kept the old row.
                request_cache.forget()
        return write


def collection() -> Optional[_Users]:
    """`sandy_users` for a module that keeps a field of its own there (`notify_prefs`,
    `stop_all`, `account_delete`): its writes forget the request's kept row too."""
    return _Users(get_db()[_COLL]) if get_db() is not None else None


def _coll():
    return collection()


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ── reads ────────────────────────────────────────────────────────────────

def get_user(user_id: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None or not user_id:
        return None
    # Read once a request (auth's language, the persona, the profile, a tool's budget…), without
    # his pages' undo copies: up to twenty whole layouts, read by `screen_layout` alone.
    from app.features.screen_layout import HISTORY_FIELD
    return request_cache.read((_COLL, user_id), lambda: coll.find_one({"_id": user_id}, {HISTORY_FIELD: 0}))


class AccountUnreadable(Exception):
    """The account's row could not be read (no database, or the read failed), so nothing is known
    of it: a request answers 503 (`api/intake`), a socket `server_error`."""


def account_row(user_id: str) -> Optional[Dict[str, Any]]:
    """`get_user` for who may come in: None only when there is no such account; raises
    `AccountUnreadable` when that cannot be known."""
    if _coll() is None:
        raise AccountUnreadable("no database")
    try:
        return get_user(user_id)
    except PyMongoError as exc:
        raise AccountUnreadable(type(exc).__name__) from exc


# The account's token generation: a token carries the one it was issued on, and only a
# token on the current one is renewed. Moving it on revokes every token issued before.
TOKEN_GEN_FIELD = "token_gen"


def move_token_generation(user_id: str) -> bool:
    """Revoke every token issued so far; False when the account or the store is not there."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    try:
        return coll.update_one({"_id": user_id}, {"$inc": {TOKEN_GEN_FIELD: 1}}).matched_count > 0
    except PyMongoError as exc:
        logger.warning("[users] generation not moved for %s: %s", user_id, exc)
        return False


def token_generation(user_id: str) -> Optional[int]:
    """The account's token generation (0 until it ever moves), None when there is no
    account; raises `AccountUnreadable` when it cannot be read."""
    row = account_row(user_id)
    return int(row.get(TOKEN_GEN_FIELD) or 0) if row else None


# ── writes ───────────────────────────────────────────────────────────────

def fresh_onboarding() -> Dict[str, Any]:
    """The get-to-know-you part of a new account (and of one just reset)."""
    return {"done": False, "preferred_name": "", "interests": [], "notes": ""}


def oauth_user(provider: str, provider_sub: str) -> Optional[Dict[str, Any]]:
    """The account a sign-in opens (its first way in or one joined later), or None."""
    coll = _coll()
    if coll is None or not provider or not provider_sub:
        return None
    return coll.find_one({"$or": [{"provider": provider, "provider_sub": provider_sub},
                                  {f"{LOGINS_FIELD}.{provider}": provider_sub}]})


def hold_address(user_id: str, email: str) -> bool:
    """Keep that the account's owner proved this address, when it holds none yet; False when it does
    or another account holds this one."""
    coll = _coll()
    if coll is None or not user_id or not email:
        return False
    try:
        return coll.update_one({"_id": user_id, VERIFIED_FIELD: {"$exists": False}},
                               {"$set": {VERIFIED_FIELD: email}}).matched_count > 0
    except DuplicateKeyError:
        logger.info("[users] the address of %s is held by another account", user_id)
        return False


def add_login(user_id: str, provider: str, provider_sub: str) -> bool:
    """One more way into the account; False when it has one of this provider's already or this one
    opens another account."""
    coll = _coll()
    if coll is None or not user_id or not provider_sub:
        return False
    try:
        return coll.update_one(
            {"_id": user_id, "provider": {"$ne": provider}, f"logins.{provider}": {"$exists": False}},
            {"$set": {f"logins.{provider}": provider_sub}}).matched_count > 0
    except DuplicateKeyError:
        return False


def upsert_from_oauth(
    provider: str,
    provider_sub: str,
    email: str = "",
    name: str = "",
    picture: str = "",
    locale: str = "ar",
    verified: bool = False,
) -> Optional[Dict[str, Any]]:
    """Find-or-create a user from a verified OAuth identity; later sign-ins refresh the profile.
    ``verified``: the provider vouched for the address, which a new account then holds. None too
    when another account took that address meanwhile."""
    coll = _coll()
    if coll is None or not provider or not provider_sub:
        return None

    now = _now()
    existing = oauth_user(provider, provider_sub)
    if existing:
        updates = {"last_seen_at": now}
        # Refresh profile fields if the provider now gives us more.
        for field, value in (("email", email), ("name", name), ("picture", picture)):
            if value and not existing.get(field):
                updates[field] = value
        coll.update_one({"_id": existing["_id"]}, {"$set": updates})
        _bump(str(existing["_id"]))
        existing.update(updates)
        return existing

    user_id = uuid.uuid4().hex
    doc: Dict[str, Any] = {
        "_id": user_id,
        "provider": provider,
        "provider_sub": provider_sub,
        "email": email,
        "name": name,
        "picture": picture,
        "locale": locale,
        "onboarding": fresh_onboarding(),
        "subscription": {"status": "none", "plan": "", "trial_ends_at": None,
                         "current_period_end": None, "source": ""},
        "created_at": now,
        "last_seen_at": now,
    }
    if verified and email:
        doc[VERIFIED_FIELD] = email.strip().lower()
    try:
        coll.insert_one(doc)
    except DuplicateKeyError:
        # Two first sign-ins raced; return the one that won.
        return oauth_user(provider, provider_sub)
    return doc


def get_email_user(email: str) -> Optional[Dict[str, Any]]:
    """The account a password opens at this (normalized) address, or None."""
    return oauth_user("email", (email or "").strip().lower())


def create_email_user(
    email: str, password_hash: str, name: str = "", verified: bool = False
) -> Optional[Dict[str, Any]]:
    """New email/password user, or None if the email is taken or the store is down.
    ``verified``: he typed the code mailed to the address."""
    coll = _coll()
    e = (email or "").strip().lower()
    if coll is None or not e or not password_hash:
        return None
    if get_email_user(e):
        return None  # already exists

    now = _now()
    user_id = uuid.uuid4().hex
    doc: Dict[str, Any] = {
        "_id": user_id,
        "provider": "email",
        "provider_sub": e,
        "email": e,
        "name": name,
        "picture": "",
        "locale": "ar",
        "password_hash": password_hash,
        "onboarding": fresh_onboarding(),
        "subscription": {"status": "none", "plan": "", "trial_ends_at": None,
                         "current_period_end": None, "source": ""},
        "created_at": now,
        "last_seen_at": now,
    }
    if verified:
        doc[VERIFIED_FIELD] = e
    try:
        coll.insert_one(doc)
    except DuplicateKeyError:
        return None  # a concurrent sign-up took this email first
    return doc


def set_onboarding(
    user_id: str,
    preferred_name: Optional[str] = None,
    interests: Optional[List[str]] = None,
    notes: Optional[str] = None,
    done: bool = True,
) -> bool:
    """Save first-run get-to-know-you answers; marks onboarding done by default."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    sets: Dict[str, Any] = {"onboarding.done": bool(done)}
    if preferred_name is not None:
        sets["onboarding.preferred_name"] = preferred_name.strip()[:80]
    if interests is not None:
        sets["onboarding.interests"] = [str(i).strip()[:60] for i in interests if str(i).strip()][:20]
    if notes is not None:
        sets["onboarding.notes"] = notes.strip()[:500]
    res = coll.update_one({"_id": user_id}, {"$set": sets})
    _bump(user_id)
    _profile_changed(user_id)
    return res.matched_count > 0


def get_currency(user_id: str) -> str:
    """The currency he chose his spending to be counted in (its ISO code); "" when he never did."""
    return str((get_user(user_id) or {}).get("currency") or "")


def is_currency(code: Any) -> bool:
    """Whether ``code`` can be chosen: a currency there is (`rates.CODES`), or "" for none."""
    from app.features.rates import CODES
    return isinstance(code, str) and (not code or code in CODES)


def set_currency(user_id: str, code: str) -> bool:
    """Counts from the next expense on; what is recorded stays as it was."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    res = coll.update_one({"_id": user_id}, {"$set": {"currency": code}})
    _bump(user_id)
    return res.matched_count > 0


def get_budget(user_id: str) -> float:
    """The monthly spending limit the user set; 0 when there is none."""
    if _coll() is None or not user_id:
        return 0.0
    doc = get_user(user_id) or {}
    value = doc.get("budget")
    return float(value) if isinstance(value, (int, float)) and value > 0 else 0.0


def set_budget(user_id: str, amount: float) -> bool:
    """0 removes the limit."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    res = coll.update_one({"_id": user_id}, {"$set": {"budget": max(float(amount), 0.0)}})
    _bump(user_id)
    return res.matched_count > 0


SPEND_LIMIT_FIELD = "spend_limit_usd"


def set_spend_limit(user_id: str, usd: Optional[float]) -> bool:
    """What he may cost to run in a month (`features/allowance`), the owner's to set: dollars, 0
    for no limit, None for the default again. False when there is no such user."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    change = {"$unset": {SPEND_LIMIT_FIELD: ""}} if usd is None else {"$set": {SPEND_LIMIT_FIELD: float(usd)}}
    return coll.update_one({"_id": user_id}, change).matched_count > 0


def set_timezone(user_id: str, zone: str) -> bool:
    """The zone the user's phone is in (an IANA name, already checked)."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    res = coll.update_one({"_id": user_id}, {"$set": {"timezone": zone}})
    _bump(user_id)
    return res.matched_count > 0


def set_language(user_id: str, language: str) -> bool:
    """The user's own language (``ar`` | ``en``): pushes, the daily nudge, limits."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    res = coll.update_one({"_id": user_id}, {"$set": {"language": language}})
    _bump(user_id)
    return res.matched_count > 0


def set_city(user_id: str, city: str) -> bool:
    """The city the app shows weather for; Sandy's «شو الطقس؟» with no city."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    # Written only when it changed: the app asks for the weather often.
    coll.update_one({"_id": user_id, "city": {"$ne": city[:80]}}, {"$set": {"city": city[:80]}})
    return True


# A draft skill may turn on by itself after two clean trials (`features/skill_store.set_auto`,
# which alone calls this, from his own session).
SKILLS_AUTO_FIELD = "skills_auto"


def skills_auto(user_id: str) -> bool:
    if _coll() is None or not user_id:
        return False
    return bool((get_user(user_id) or {}).get(SKILLS_AUTO_FIELD))


def set_skills_auto(user_id: str, on: bool) -> bool:
    coll = _coll()
    if coll is None or not user_id:
        return False
    return coll.update_one({"_id": user_id}, {"$set": {SKILLS_AUTO_FIELD: bool(on)}}).matched_count == 1


# His «reply on the robot» switch (`features/robot_voice`): her chat replies spoken by the
# robot, and the app's call heard from its speaker.
REPLY_ON_ROBOT_FIELD = "reply_on_robot"


def reply_on_robot(user_id: str) -> bool:
    if _coll() is None or not user_id:
        return False
    return bool((get_user(user_id) or {}).get(REPLY_ON_ROBOT_FIELD))


def set_reply_on_robot(user_id: str, on: bool) -> bool:
    coll = _coll()
    if coll is None or not user_id:
        return False
    return coll.update_one({"_id": user_id},
                           {"$set": {REPLY_ON_ROBOT_FIELD: bool(on)}}).matched_count == 1


# Where a task's results are emailed (`notify/mail.py`): {address, confirmed, token, asked_at}.
NOTIFY_EMAIL_FIELD = "notify_email"


def get_notify_email(user_id: str) -> Dict[str, Any]:
    coll = _coll()
    if coll is None or not user_id:
        return {}
    doc = coll.find_one({"_id": user_id}, {NOTIFY_EMAIL_FIELD: 1}) or {}
    saved = dict(doc.get(NOTIFY_EMAIL_FIELD) or {})
    if saved.get("asked_at") is not None:
        saved["asked_at"] = as_utc(saved["asked_at"])
    return saved


def set_notify_email(user_id: str, value: Optional[Dict[str, Any]]) -> bool:
    """Keep it, or with None forget it."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    change = ({"$set": {NOTIFY_EMAIL_FIELD: value}} if value
              else {"$unset": {NOTIFY_EMAIL_FIELD: ""}})
    return coll.update_one({"_id": user_id}, change).matched_count > 0


NOTIFY_LINKS_FIELD = "notify_links"


def take_notify_link(user_id: str, at: datetime, since: datetime, most: int) -> bool:
    """A place for one more confirmation link at ``at``, before it is sent: False when ``most``
    went since ``since``, however many ask at once. Kept apart from the address, so forgetting it
    does not start the count again."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    coll.update_one({"_id": user_id}, {"$pull": {NOTIFY_LINKS_FIELD: {"$lt": since}}})
    return coll.update_one({"_id": user_id, f"{NOTIFY_LINKS_FIELD}.{most - 1}": {"$exists": False}},
                           {"$push": {NOTIFY_LINKS_FIELD: at}}).modified_count > 0


def give_back_notify_link(user_id: str, at: datetime) -> None:
    """The link of `take_notify_link` never left."""
    coll = _coll()
    if coll is not None and user_id:
        coll.update_one({"_id": user_id}, {"$pull": {NOTIFY_LINKS_FIELD: at}})


def user_by_notify_token(token_hash: str) -> Optional[str]:
    """The account whose confirmation link carries this token; the one read across accounts,
    since the link is opened signed out."""
    coll = _coll()
    if coll is None or not token_hash:
        return None
    doc = coll.find_one({f"{NOTIFY_EMAIL_FIELD}.token": token_hash}, {"_id": 1})
    return str(doc["_id"]) if doc else None


def get_nudge_answers(user_id: str) -> Dict[str, Any]:
    """{qid: answer} for the daily-nudge questions."""
    coll = _coll()
    if coll is None or not user_id:
        return {}
    doc = coll.find_one({"_id": user_id}, {"onboarding.nudge_answers": 1}) or {}
    return ((doc.get("onboarding") or {}).get("nudge_answers")) or {}


def get_nudge_skips(user_id: str) -> Dict[str, str]:
    """{qid: his local day he last skipped it, YYYY-MM-DD}."""
    coll = _coll()
    if coll is None or not user_id:
        return {}
    doc = coll.find_one({"_id": user_id}, {"onboarding.nudge_skipped": 1}) or {}
    return ((doc.get("onboarding") or {}).get("nudge_skipped")) or {}


def record_nudge_skip(user_id: str, qid: str, day: str) -> bool:
    coll = _coll()
    if coll is None or not user_id or not qid:
        return False
    return coll.update_one({"_id": user_id},
                           {"$set": {f"onboarding.nudge_skipped.{qid}": day}}).matched_count > 0


def record_nudge_answer(user_id: str, qid: str, answer: str) -> bool:
    coll = _coll()
    qid = (qid or "").strip()
    answer = (answer or "").strip()[:300]
    if coll is None or not user_id or not qid or not answer:
        return False
    res = coll.update_one(
        {"_id": user_id},
        {"$set": {f"onboarding.nudge_answers.{qid}": answer, "last_seen_at": _now()}},
    )
    _bump(user_id)
    _profile_changed(user_id)
    return res.matched_count > 0


# Who writes a chat reply that needs no tool: the light model (auto) or the big one, always
# (`brain/router.py`; a step with a tool is the big one's either way).
REPLY_MODELS = ("auto", "big")
# How long she answers (`brain/reply_length.py`).
REPLY_LENGTHS = ("auto", "short", "normal", "long")
_DEFAULT_PERSONA: Dict[str, Any] = {"dialect": "palestinian", "custom_instructions": "",
                                    "reply_model": "auto", "reply_length": "auto"}


def get_persona(user_id: str) -> Dict[str, Any]:
    """Dialect, custom instructions, which model replies and how long, or the defaults."""
    if _coll() is None or not user_id:
        return dict(_DEFAULT_PERSONA)
    persona = (get_user(user_id) or {}).get("persona") or {}
    return {
        "dialect": str(persona.get("dialect") or _DEFAULT_PERSONA["dialect"]),
        "custom_instructions": str(persona.get("custom_instructions") or ""),
        "reply_model": str(persona.get("reply_model") or _DEFAULT_PERSONA["reply_model"]),
        "reply_length": str(persona.get("reply_length") or _DEFAULT_PERSONA["reply_length"]),
    }


def dialect_changed_at(user_id: str) -> Optional[datetime]:
    """When he last changed her dialect; None when he never did. What she said before it is in
    another dialect (`past_turns.messages`)."""
    if _coll() is None or not user_id:
        return None
    return as_utc(((get_user(user_id) or {}).get("persona") or {}).get("dialect_at"))


def set_persona(
    user_id: str,
    dialect: Optional[str] = None,
    custom_instructions: Optional[str] = None,
    reply_model: Optional[str] = None,
    reply_length: Optional[str] = None,
) -> bool:
    """Pass ``""`` for custom_instructions to reset it."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    sets: Dict[str, Any] = {}
    if dialect is not None:
        sets["persona.dialect"] = dialect.strip()[:30]
        # The app's screen saves every field each time: only another dialect is a change.
        if sets["persona.dialect"] != get_persona(user_id)["dialect"]:
            sets["persona.dialect_at"] = _now()
    if custom_instructions is not None:
        sets["persona.custom_instructions"] = custom_instructions.strip()[:2000]
    if reply_model is not None:
        if reply_model not in REPLY_MODELS:
            return False
        sets["persona.reply_model"] = reply_model
    if reply_length is not None:
        if reply_length not in REPLY_LENGTHS:
            return False
        sets["persona.reply_length"] = reply_length
    if not sets:
        return True
    res = coll.update_one({"_id": user_id}, {"$set": sets})
    _bump(user_id)
    _profile_changed(user_id)
    return res.matched_count > 0


def set_subscription(
    user_id: str,
    status: str,
    plan: str = "",
    trial_ends_at: Optional[datetime] = None,
    current_period_end: Optional[datetime] = None,
    source: str = "",
    event_at: Optional[datetime] = None,
) -> str:
    """Save the subscription as of `event_at`: "saved", "stale" (a newer event is already
    saved: events arrive out of order), or "unknown_user". Raises when the store is down,
    so the caller can ask for the event again."""
    coll = _coll()
    if coll is None:
        raise RuntimeError("users store unavailable")
    if not user_id:
        return "unknown_user"
    sets = {
        "subscription.status": status,
        "subscription.plan": plan,
        "subscription.trial_ends_at": trial_ends_at,
        "subscription.current_period_end": current_period_end,
        "subscription.source": source,
    }
    match: Dict[str, Any] = {"_id": user_id}
    if event_at is not None:
        sets["subscription.event_at"] = event_at
        match["$or"] = [{"subscription.event_at": {"$exists": False}},
                        {"subscription.event_at": None},
                        {"subscription.event_at": {"$lte": event_at}}]
    res = coll.update_one(match, {"$set": sets})
    if res.matched_count:
        _bump(user_id)
        return "saved"
    return "stale" if coll.find_one({"_id": user_id}, {"_id": 1}) else "unknown_user"


# What the app's consent screen names as sent to the AI services, and to whom. Move it when
# that changes (a new service, a new kind of data): everyone is asked again.
AI_CONSENT_VERSION = 1
AI_CONSENT_FIELD = "ai_consent"


def needs_ai_consent(user: Optional[Dict[str, Any]]) -> bool:
    """True until he agreed to the current version of what is sent to the AI services."""
    kept = (user or {}).get(AI_CONSENT_FIELD) or {}
    version = kept.get("version") if isinstance(kept, dict) else None
    return not (isinstance(version, int) and version >= AI_CONSENT_VERSION)


def set_ai_consent(user_id: str) -> bool:
    """He agreed, on the app's consent screen, to the current version."""
    coll = _coll()
    if coll is None or not user_id:
        return False
    res = coll.update_one({"_id": user_id}, {"$set": {AI_CONSENT_FIELD: {
        "version": AI_CONSENT_VERSION, "at": datetime.now(timezone.utc)}}})
    _bump(user_id)
    return res.matched_count > 0


def mark_listen_consent(user_id: str) -> None:
    """She told him, once, that the people he talks with should know she is listening."""
    coll = _coll()
    if coll is None or not user_id:
        return
    coll.update_one({"_id": user_id}, {"$set": {"listen_consent_at": datetime.now(timezone.utc)}})
    _bump(user_id)


def set_brief_told(user_id: str, day: str, at: datetime) -> None:
    """His day's brief was given on ``day`` (his clock) at ``at`` (`features/day_brief.py`)."""
    coll = _coll()
    if coll is None or not user_id:
        return
    coll.update_one({"_id": user_id}, {"$set": {"brief_told": {"day": day, "at": at}}})


def brief_told(user_id: str) -> Dict[str, Any]:
    """{day, at} of the last brief given, or {}."""
    return dict((get_user(user_id) or {}).get("brief_told") or {})


def listen_consent_told(user_id: str) -> bool:
    return bool((get_user(user_id) or {}).get("listen_consent_at"))


def is_subscriber(user_id: str) -> bool:
    """True while the user has paid or trial access."""
    return has_live_subscription(get_user(user_id))


def has_live_subscription(user: Optional[Dict[str, Any]]) -> bool:
    if not user:
        return False
    sub = user.get("subscription") or {}
    if sub.get("status") not in ("active", "trialing"):
        return False
    end = as_utc(sub.get("current_period_end") or sub.get("trial_ends_at"))
    return end is None or end > _now()

"""One account per person: which account a sign-in opens, and when two ways in are the same one.

An account opens with its first way in (`provider`, `provider_sub`) and with any joined to it
later (`logins`). A new way in is joined only on an address BOTH sides proved: the account holds
it (`verified_email`) and the one signing in has just shown it is theirs (Google or Apple say it is
verified, or the code mailed to it was typed). An account from before addresses were confirmed
holds none, so nothing is joined to it by its address alone: whoever opened it may have typed
someone else's. Its owner is told to open it his old way once, which proves it.

`verified_email` is unique, so two accounts never hold one address however their sign-ins race.
Accounts that were already apart stay apart; `scripts/split_accounts.py` counts them.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from app.features import push_tokens_store, users_store
from app.features.users_store import TOKEN_GEN_FIELD, VERIFIED_FIELD

logger = logging.getLogger(__name__)


class Elsewhere(Exception):
    """The address belongs to an account this way in may not open; its text is the phrase to say."""


def _norm(email: str) -> str:
    return (email or "").strip().lower()


def holder(email: str) -> Optional[Dict[str, Any]]:
    """The account that proved this address, or None."""
    coll = users_store.collection()
    return coll.find_one({VERIFIED_FIELD: _norm(email)}) if coll is not None and _norm(email) else None


def _unproven(email: str) -> Optional[Dict[str, Any]]:
    """An account that carries the address and never proved it."""
    coll = users_store.collection()
    if coll is None:
        return None
    asked = {"$in": sorted({_norm(email), (email or "").strip()})}
    return coll.find_one({"email": asked, VERIFIED_FIELD: {"$exists": False}})


def known(email: str) -> bool:
    """Whether any account has to do with this address (what a «forgot» code is mailed for)."""
    return bool(users_store.get_email_user(email) or holder(email) or _unproven(email))


def account_for(provider: str, sub: str, email: str) -> Optional[Dict[str, Any]]:
    """The account this way in opens, joined to the one holding ``email`` when it is new; None when
    there is none yet. ``email`` is one the caller has just proved, or "". `Elsewhere` when the
    address is an account's this way in may not open."""
    user = users_store.oauth_user(provider, sub)
    if user:
        if not user.get(VERIFIED_FIELD) and users_store.hold_address(user["_id"], _norm(email)):
            user[VERIFIED_FIELD] = _norm(email)
        return user
    if not _norm(email) or not users_store.is_available():
        return None
    user = holder(email)
    if user is None:
        older = _unproven(email)
        if older is None:
            return None
        way = older.get("provider")
        raise Elsewhere({"email": "older_password", "google": "older_google",
                         "apple": "older_apple"}.get(str(way), "account_elsewhere"))
    if users_store.add_login(user["_id"], provider, sub):
        logger.info("[sign_ins] %s joined to account %s", provider, user["_id"])
    user = users_store.oauth_user(provider, sub)   # joined now, or by the same sign-in twice at once
    if user is None:
        # A second Google (or Apple) identity on one address is an address given to someone else.
        raise Elsewhere("account_elsewhere")
    return user


def drop_push(user_id: str, keep: str = "") -> None:
    """Notifications stop on every phone of the account but the one whose token is ``keep``."""
    for token in push_tokens_store.tokens_for_user(user_id):
        if token != keep:
            push_tokens_store.unregister_token(token, user_id=user_id)


def set_password(user_id: str, password_hash: str, keep_push: str = "",
                 instead_of: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The new password, and every token issued before it dead, in one write; the account as it is
    now. ``instead_of``: only while this is still the password kept. None when nothing changed."""
    from app.api.auth_handlers import forget_generation

    coll = users_store.collection()
    if coll is None or not user_id or not password_hash:
        return None
    match = {"_id": user_id} if instead_of is None else {"_id": user_id, "password_hash": instead_of}
    changed = coll.update_one(match, {"$set": {"password_hash": password_hash},
                                      "$inc": {TOKEN_GEN_FIELD: 1}}).matched_count
    forget_generation(user_id)
    if not changed:
        return None
    drop_push(user_id, keep_push)
    return coll.find_one({"_id": user_id})


def password_by_mail(email: str, password_hash: str, may_open: bool) -> Optional[Dict[str, Any]]:
    """The account of an address whose code was just typed, on this password: his own (the old
    password, its sessions and its phones' notifications gone), or a new one when ``may_open``.
    None when there is none and none may open."""
    email = _norm(email)
    # Before this address was proved, someone else may have opened the account and pointed its
    # results at an inbox of his own.
    older = users_store.get_email_user(email)
    first_proof = bool(older and not older.get(VERIFIED_FIELD))
    user = account_for("email", email, email)
    if user is None:
        return users_store.create_email_user(email, password_hash, verified=True) if may_open else None
    if first_proof and users_store.get_notify_email(user["_id"]).get("address") != email:
        users_store.set_notify_email(user["_id"], None)
    return set_password(user["_id"], password_hash)

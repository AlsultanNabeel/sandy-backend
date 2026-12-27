"""Who may hold a voice call right now: one per account, across workers, and a few per process.

One call per account, kept in Mongo so both gunicorn workers see it. A day's minutes are
read once when a call opens, so two calls at once would each be handed the whole of what
is left; with one at a time they cannot be. The same device calling again (a board back
within its grace, the app reconnecting) replaces its old call, which reads the claim every
`REPLACED_S` and ends once another call holds it, on whichever worker it runs (the new call
cannot resume the Gemini session while the old one still holds it); another device of the account is refused while the call is
live. The claim is a lease renewed by the call's heartbeat, so a worker that died holding
one frees it within `LEASE_S`; a call whose claim never landed or lapsed takes it back on
its next heartbeat unless another call holds it by then.
"""
from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Tuple

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.api.voice_ws._config import MAX_CALLS_PER_PROCESS, logger
from app.db import get_db

_COLL = "sandy_voice_calls"
LEASE_S = 30.0
HEARTBEAT_S = 10.0
# How often a call reads whether a newer call of its device took the claim (`replaced`).
REPLACED_S = 1.0

_index_on: Any = None   # the database its TTL index was made on

# This process's calls: each one's token, account and device, and the tokens told to end.
_here: Dict[str, Tuple[str, str]] = {}
_to_end: set = set()
END_WAIT_S = 6.0


def _coll():
    global _index_on
    db = get_db()
    if db is None:
        return None
    coll = db[_COLL]
    if _index_on is not db:
        # Belt and braces: the claim query ignores an expired lease anyway.
        coll.create_index("until", expireAfterSeconds=0)
        _index_on = db
    return coll


def claim(account: str, device: str) -> Optional[str]:
    """The call's token, or None when another device of the account holds a live call.

    With no database (or a failing one) the call goes ahead unclaimed: the lock guards
    minutes, it is not worth a refused call."""
    token = uuid.uuid4().hex
    try:
        coll = _coll()
        if coll is None or not account:
            _here[token] = (account, device)
            return token
        now = datetime.now(timezone.utc)
        coll.find_one_and_update(
            {"_id": account, "$or": [{"until": {"$lt": now}}, {"device": device}]},
            {"$set": {"token": token, "device": device,
                      "until": now + timedelta(seconds=LEASE_S)}},
            upsert=True,
        )
    except DuplicateKeyError:
        return None
    except PyMongoError as exc:
        logger.warning("[voice_ws] call claim skipped (database): %s", exc)
    _here[token] = (account, device)
    return token


def still_ours(account: str, token: str, device: str) -> bool:
    """Renew the lease; False only once another call holds the account.

    A claim that never landed (its write failed) or lapsed (renewals failed past the
    lease and the TTL removed it) is taken back when nobody else holds a live one."""
    try:
        coll = _coll()
        if coll is None or not account:
            return True
        now = datetime.now(timezone.utc)
        coll.update_one(
            {"_id": account, "$or": [{"until": {"$lt": now}}, {"token": token}]},
            {"$set": {"token": token, "device": device,
                      "until": now + timedelta(seconds=LEASE_S)}},
            upsert=True)
        return True
    except DuplicateKeyError:
        return False
    except PyMongoError as exc:
        logger.warning("[voice_ws] call lease not renewed (database): %s", exc)
        return True


def replaced(account: str, token: str) -> bool:
    """A live claim of the account is held by another call: this one was replaced. A read only;
    False when there is no claim or it cannot be read (the heartbeat decides then)."""
    try:
        coll = _coll()
        if coll is None or not account:
            return False
        row = coll.find_one({"_id": account, "until": {"$gte": datetime.now(timezone.utc)}},
                            {"token": 1})
    except PyMongoError as exc:
        logger.warning("[voice_ws] could not read whether the call was replaced: %s", exc)
        return False
    return bool(row) and row.get("token") != token


def told_to_end(token: str) -> bool:
    return token in _to_end


def end_for(account: str) -> bool:
    """Every call of the account in this process is ended and waited for, before its data goes:
    a call still open would write into what was erased. False when one is still closing."""
    until = time.monotonic() + END_WAIT_S
    while True:
        mine = [t for t, (who, _) in list(_here.items()) if who == account]
        if not mine:
            return True
        _to_end.update(mine)
        if time.monotonic() >= until:
            logger.warning("[voice_ws] a call of an account being erased is still closing")
            return False
        time.sleep(0.05)


def end_on(device: str) -> None:
    """The robot changed hands: a call open on it, in the name of who had it, ends."""
    _to_end.update(t for t, (_, on) in list(_here.items()) if on == device)


def live(account: str) -> bool:
    """Whether the account has a call open now (its lease still renewed); False when it cannot
    be read, so what would be said on it goes to his phone instead."""
    try:
        coll = _coll()
        return coll is not None and bool(account) and coll.find_one(
            {"_id": account, "until": {"$gte": datetime.now(timezone.utc)}}, {"_id": 1}) is not None
    except PyMongoError as exc:
        logger.warning("[voice_ws] could not read whether a call is open: %s", exc)
        return False


def device_on_call(account: str) -> str:
    """The device holding the account's call now, or "" (none, or it cannot be read)."""
    try:
        coll = _coll()
        if coll is None or not account:
            return ""
        row = coll.find_one({"_id": account, "until": {"$gte": datetime.now(timezone.utc)}},
                            {"device": 1})
        return str((row or {}).get("device") or "")
    except PyMongoError as exc:
        logger.warning("[voice_ws] could not read which device is on a call: %s", exc)
        return ""


def release(account: str, token: str) -> None:
    """The call is over: its claim goes (never a newer call's)."""
    _here.pop(token, None)
    _to_end.discard(token)
    try:
        coll = _coll()
        if coll is not None and account:
            coll.delete_one({"_id": account, "token": token})
    except PyMongoError as exc:
        logger.warning("[voice_ws] call claim not released (it expires): %s", exc)


# Calls (and enrolments) this process serves at once: each holds one of gunicorn's threads
# for its whole length, and the rest of the API needs some.
slots = threading.BoundedSemaphore(MAX_CALLS_PER_PROCESS)

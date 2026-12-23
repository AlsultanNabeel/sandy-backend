"""A dropped call's Gemini session handle, kept a minute so the device back within its grace
takes the call up where it was, whichever gunicorn worker it lands on.

It was a dict in the process: a reconnect served by the other worker found nothing and opened a
fresh session, so she forgot the call so far. Now it lives in Mongo, as the call's claim does
(`calls`): one row per account and device, the handle, the model that made it (a handle opens
only on its own model) and when it lapses, nothing else (no words, no key). Taking it removes it, so one handle resumes one call. The database drops a
lapsed row by itself (TTL on `until`), and a take never returns one past it. Both calls are
sync and can block on the database: the call's side runs them off its loop with a time limit
(`session._kept_handle`), and a failure is a fresh session, never a refused call.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional, Tuple

from pymongo.errors import PyMongoError

from app.api.voice_ws._config import logger
from app.db import get_db

_COLL = "sandy_voice_resume"
# A board's grace is 15 s; kept well past it, never long.
KEPT_S = 60.0
# A Live handle is a short opaque string; anything past this is not one, and is not kept.
MAX_HANDLE = 2048
MAX_MODEL = 128

_index_on: Any = None   # the database its TTL index was made on


def _coll():
    global _index_on
    db = get_db()
    if db is None:
        return None
    coll = db[_COLL]
    if _index_on is not db:
        coll.create_index("until", expireAfterSeconds=0)
        _index_on = db
    return coll


def _key(account: str, device: str) -> str:
    return f"{account}:{device}"


def keep(account: str, device: str, handle: str, model: str) -> bool:
    """Keep the handle, and the model it was made on, for this account's device for `KEPT_S`;
    False when it was not kept."""
    if not account or not device or not isinstance(handle, str) or not handle:
        return False
    if not isinstance(model, str) or not model or len(model) > MAX_MODEL:
        return False
    if len(handle) > MAX_HANDLE:
        logger.warning("[voice_ws] a resume handle of %d characters was not kept", len(handle))
        return False
    try:
        coll = _coll()
        if coll is None:
            return False
        coll.replace_one({"_id": _key(account, device)},
                         {"account": account, "device": device, "handle": handle, "model": model,
                          "until": datetime.now(timezone.utc) + timedelta(seconds=KEPT_S)},
                         upsert=True)
    except PyMongoError as exc:
        logger.warning("[voice_ws] resume handle not kept (database): %s", exc)
        return False
    return True


def drop(account: str, device: str) -> None:
    """The call ended as calls do: nothing of it is taken up by the next one."""
    if not account or not device:
        return
    try:
        coll = _coll()
        if coll is not None:
            coll.delete_one({"_id": _key(account, device), "account": account})
    except PyMongoError as exc:
        logger.warning("[voice_ws] resume handle not dropped (database): %s", exc)


def take(account: str, device: str) -> Optional[Tuple[str, str]]:
    """This account's device's kept handle and its model, removed as they are taken; None when
    there is none, it lapsed, it has no model, or the database failed."""
    if not account or not device:
        return None
    try:
        coll = _coll()
        if coll is None:
            return None
        row = coll.find_one_and_delete({"_id": _key(account, device), "account": account})
    except PyMongoError as exc:
        logger.warning("[voice_ws] resume handle not read (database): %s", exc)
        return None
    if not row:
        return None
    until = row.get("until")
    if not (isinstance(until, datetime)
            and (until if until.tzinfo else until.replace(tzinfo=timezone.utc))
            > datetime.now(timezone.utc)):
        return None
    handle, model = row.get("handle"), row.get("model")
    if isinstance(handle, str) and handle and isinstance(model, str) and model:
        return handle, model
    return None

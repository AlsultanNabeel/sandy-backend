"""What waits to be said on a call he has open (phase nine): a background job he asked for that
ended while the call is still on (`features/jobs.tell`).

The one place the server begins a turn of hers on a call (`ARCHITECTURE_MAP.md` §2.4e): the
call's bridge takes a row at a quiet moment (not replying, not listening, no turn of his open)
and has her say it (`session._live_to_device._inbox_loop`). A row not taken within `SAY_S` is
told on his phone instead; whichever comes first claims it, so it is never both.

``sandy_call_inbox`` rows: {user_id, job_id, text (sealed), status waiting|spoken|pushed, at,
expire_at}; gone after a day.
"""
from __future__ import annotations

import contextvars
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

from pymongo.errors import PyMongoError

from app.db import get_db

logger = logging.getLogger(__name__)

COLLECTION = "sandy_call_inbox"
WAITING, SPOKEN, PUSHED = "waiting", "spoken", "pushed"
SAY_S = 30.0
KEEP = timedelta(days=1)


def init_inbox(mongo_db) -> None:
    if mongo_db is None:
        return
    try:
        mongo_db[COLLECTION].create_index([("user_id", 1), ("status", 1), ("at", 1)], background=True)
        mongo_db[COLLECTION].create_index("expire_at", expireAfterSeconds=0, background=True)
    except PyMongoError as exc:
        logger.warning("[inbox] index skipped: %s", exc)


def _coll():
    db = get_db()
    return db[COLLECTION] if db is not None else None


def put(user_id: str, job_id: str, text: str, *, then: Callable[[], Any]) -> bool:
    """``text`` waits for his open call; ``then`` runs if it is not said within `SAY_S`."""
    from app.blocks import _base
    from app.utils.ltm_crypto import encrypt_field
    coll = _coll()
    if coll is None or not user_id:
        return False
    row_id, now = _base.new_id(), datetime.now(timezone.utc)
    try:
        coll.insert_one({"_id": row_id, "user_id": str(user_id), "job_id": str(job_id),
                         "text": encrypt_field(text), "status": WAITING, "at": now,
                         "expire_at": now + KEEP})
    except PyMongoError:
        logger.warning("[inbox] could not keep what waits for the call", exc_info=True)
        return False
    ctx = contextvars.copy_context()
    timer = threading.Timer(SAY_S, lambda: ctx.run(_lapsed, row_id, then))
    timer.daemon = True
    timer.start()
    return True


def _claim(query: Dict[str, Any], status: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None:
        return None
    try:
        return coll.find_one_and_update({**query, "status": WAITING}, {"$set": {"status": status}},
                                        sort=[("at", 1)])
    except PyMongoError:
        logger.warning("[inbox] could not claim a row", exc_info=True)
        return None


def _lapsed(row_id: str, then: Callable[[], Any]) -> None:
    if _claim({"_id": row_id}, PUSHED) is None:
        return
    try:
        then()
    except (PyMongoError, OSError, RuntimeError, ValueError):  # a timer thread: logged, never raised
        logger.exception("[inbox] what was not said on the call was not pushed either")


def take(user_id: str) -> Optional[Dict[str, Any]]:
    """The oldest row waiting for his call, now his call's to say: {job_id, text}; None."""
    from app.utils.ltm_crypto import decrypt_field
    row = _claim({"user_id": str(user_id)}, SPOKEN) if user_id else None
    if row is None:
        return None
    return {"job_id": row.get("job_id"), "text": decrypt_field(row.get("text") or "")}

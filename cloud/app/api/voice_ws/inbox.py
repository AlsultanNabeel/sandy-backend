"""What waits to be said on a call he has open (phase nine): a background job he asked for that
ended while the call is still on (`features/jobs.tell`).

The one place the server begins a turn of hers on a call (`ARCHITECTURE_MAP.md` §2.4e): the
call's bridge takes a row at a quiet moment (not replying, not listening, no turn of his open)
and has her say it (`live_relay._live_to_device._inbox_loop`). A row not taken within `SAY_S` is
told on his phone instead; whichever comes first claims it, so it is never both. One the call
dropped while she was being told it goes to his phone too (`unsaid`).

``sandy_call_inbox`` rows: {user_id, job_id, text (sealed), status waiting|spoken|pushed, at,
expire_at}; gone after a day.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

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
        # The minute's `sweep`, across accounts.
        mongo_db[COLLECTION].create_index([("status", 1), ("at", 1)], background=True)
    except PyMongoError as exc:
        logger.warning("[inbox] index skipped: %s", exc)


def _coll():
    db = get_db()
    return db[COLLECTION] if db is not None else None


def put(user_id: str, job_id: str, text: str) -> bool:
    """``text`` waits for his open call; his phone is told if it is not said within `SAY_S`."""
    from app.blocks import _base
    from app.brain import lang
    from app.utils.ltm_crypto import encrypt_field
    coll = _coll()
    if coll is None or not user_id:
        return False
    row_id, now = _base.new_id(), datetime.now(timezone.utc)
    try:
        coll.insert_one({"_id": row_id, "user_id": str(user_id), "job_id": str(job_id),
                         "text": encrypt_field(text), "status": WAITING, "at": now,
                         "lang": lang.current(), "expire_at": now + KEEP})
    except PyMongoError:
        logger.warning("[inbox] could not keep what waits for the call", exc_info=True)
        return False
    timer = threading.Timer(SAY_S, _to_phone, ({"_id": row_id},))
    timer.daemon = True
    timer.start()
    return True


def _claim(query: Dict[str, Any], status: str, was: str = WAITING) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None:
        return None
    try:
        return coll.find_one_and_update({**query, "status": was}, {"$set": {"status": status}},
                                        sort=[("at", 1)])
    except PyMongoError:
        logger.warning("[inbox] could not claim a row", exc_info=True)
        return None


def _to_phone(query: Dict[str, Any], was: str = WAITING) -> bool:
    """The row of ``query`` told on his phone, once; False when there is none to tell."""
    from app.brain import lang
    from app.features import jobs
    from app.utils.ltm_crypto import decrypt_field
    from app.utils.user_profiles import active_user_profile_context, as_user
    row = _claim(query, PUSHED, was)
    if row is None:
        return False
    uid = row["user_id"]
    try:
        with active_user_profile_context(as_user(uid)), \
                lang.using(row.get("lang") or lang.AR):
            jobs.push(uid, decrypt_field(row.get("text") or ""))
    except (PyMongoError, OSError, RuntimeError, ValueError):  # a timer thread: logged, never raised
        logger.exception("[inbox] what was not said on the call was not pushed either")
    return True


def take(user_id: str) -> Optional[Dict[str, Any]]:
    """The oldest row waiting for his call, now his call's to say: {id, job_id, text}; None."""
    from app.utils.ltm_crypto import decrypt_field
    row = _claim({"user_id": str(user_id)}, SPOKEN) if user_id else None
    if row is None:
        return None
    return {"id": row["_id"], "job_id": row.get("job_id"), "text": decrypt_field(row.get("text") or "")}


def unsaid(row_id: str) -> None:
    """The call dropped as she was being told: his phone is told instead."""
    _to_phone({"_id": row_id}, was=SPOKEN)


def sweep() -> None:
    """What waited on a call when the process stopped, its timer gone with it: told on his phone
    (every minute, `schedule_runner`)."""
    old = datetime.now(timezone.utc) - timedelta(seconds=2 * SAY_S)
    while _to_phone({"at": {"$lt": old}}):
        pass

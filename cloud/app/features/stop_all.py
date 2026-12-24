"""The emergency stop: «وقّفي كل شي», by talk, on the call, or from the app (behind the `browser`
switch). Typed in the chat it stops by the code itself (`asks`, `loop`), never left to the model.

Stopped (`sandy_users.stopped_at`), an account's tasks do not run and count no failure
(`task_runner.run`), the browser's tools refuse (`tools_browser`), and every browser job still
running stops and closes its session (`browser_sessions.stop_for`), as every background job does
(`jobs.stop_for`). Reminders still ring: they are his, not work Sandy does on her own. One word or one
tap (`resume`) brings it all back. A reset forgets it (`account_delete.USER_ROW_FORGOTTEN`).
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone

from pymongo.errors import PyMongoError

from app.features import users_store

logger = logging.getLogger(__name__)

FIELD = "stopped_at"


# A chat message that is the stop and nothing else, said to her or not (`asks`).
_ASKS = re.compile(r"^(?:(?:يا\s+)?ساندي\s+)?(?:وقفي|وقف|اوقفي|وقفو|توقفي|توقف|توقفو)"
                   r"\s+(?:كل\s*شي|كل\s*اشي|كل\s*شيء)(?:\s+ساندي)?$"
                   r"|^(?:sandy\s+)?stop\s+(?:everything|it\s+all|all)(?:\s+now)?(?:\s+sandy)?$", re.I)
_DIACRITICS = re.compile(r"[\u064b-\u0652\u0640]")
# Marks and anything that is no letter or digit (an emoji, a symbol) read as a space.
_MARKS = re.compile(r"[^\w]+|_+")


def asks(message: str) -> bool:
    """Whether a chat message is the emergency stop itself (the loop stops at once, whatever the
    model would do); a message that only mentions stopping is not."""
    words = _MARKS.sub(" ", _DIACRITICS.sub("", str(message or ""))).strip()
    words = words.replace("أ", "ا").replace("إ", "ا")
    return bool(_ASKS.match(words))


def stopped(user_id: str) -> bool:
    """Whether the account is stopped; a read that fails is not a stop (logged)."""
    coll = users_store.collection()
    if coll is None or not user_id:
        return False
    try:
        row = coll.find_one({"_id": str(user_id)}, {FIELD: 1}) or {}
    except PyMongoError:
        logger.warning("[stop] could not read whether %s is stopped", user_id, exc_info=True)
        return False
    return bool(row.get(FIELD))


def _set(user_id: str, value) -> bool:
    coll = users_store.collection()
    if coll is None or not user_id:
        return False
    change = {"$set": {FIELD: value}} if value else {"$unset": {FIELD: ""}}
    try:
        return coll.update_one({"_id": str(user_id)}, change).matched_count == 1
    except PyMongoError:
        logger.warning("[stop] could not change %s", user_id, exc_info=True)
        return False


def stop(user_id: str) -> bool:
    """Everything of this account's own work stops now; True once it is kept."""
    from app.features import browser_sessions
    kept = _set(user_id, datetime.now(timezone.utc))
    try:
        browser_sessions.stop_for(str(user_id))
    except (RuntimeError, OSError, ValueError, PyMongoError):  # the stop itself is still kept
        logger.exception("[stop] the browser's fills did not stop for %s", user_id)
    from app.features import jobs
    jobs.stop_for(str(user_id))
    return kept


def resume(user_id: str) -> bool:
    """It all goes on again; True once it is kept."""
    return _set(user_id, None)

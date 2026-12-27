"""«إيقاف» from the app: a reply stopped midway.

The running turn checks between its steps and runs no further tool once stopped, and
Sandy's memory of the thread keeps only what was shown, marked as cut, so she knows
the user did not get the rest. One doc per thread in `turn_stops`, taken by the turn;
one never taken expires after a day (TTL on `at`) and goes with the account.
"""

from __future__ import annotations

import contextvars
import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional

from pymongo.errors import PyMongoError

from app.db import get_db

logger = logging.getLogger(__name__)

_COLL = "turn_stops"
# A stop older than this belongs to a turn long over.
_FRESH = timedelta(minutes=10)
# How often a running turn reads the database for a stop this process did not take (another
# gunicorn worker or dyno took the app's request): such a stop is seen within this and one round
# trip. One this process took is seen at once (`_heard`).
POLL_S = 1.0

# The stops this process took, by thread key: when each came. A turn checks here, not the
# database, before each step and tool: a read there was a round trip at every check (20 Dec
# 2026). Pruned past `_FRESH` on every write.
_heard: Dict[str, datetime] = {}
_heard_lock = threading.Lock()
CUT_NOTE = "[وقّف الرد هون قبل ما أكمّل، فما وصله الباقي]"


def _key(user_id: str, thread_id: str) -> str:
    return f"{user_id}:{thread_id}"


def request(user_id: str, thread_id: str, partial: str) -> None:
    db = get_db()
    if db is None:
        return
    now = datetime.now(timezone.utc)
    db[_COLL].replace_one({"_id": _key(user_id, thread_id)},
                          {"partial": partial, "at": now}, upsert=True)
    with _heard_lock:
        for key in [k for k, at in _heard.items() if now - at >= _FRESH]:
            del _heard[key]
        _heard[_key(user_id, thread_id)] = now


def _grain(at: datetime) -> datetime:
    """Mongo keeps milliseconds: compared at that grain, or a stop made in the turn's first
    millisecond would look older than the turn."""
    return at.replace(microsecond=at.microsecond // 1000 * 1000)


def _fresh(doc, since: Optional[datetime]) -> bool:
    """Recent, and made while this turn ran (`since` = when it began): a stop that
    arrived as the previous turn ended must not cut the next one."""
    at = (doc or {}).get("at")
    if not isinstance(at, datetime):
        return False
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    if since is not None and at < _grain(since):
        return False
    return datetime.now(timezone.utc) - at < _FRESH


class Watch:
    """Whether the app stopped one running turn, asked before each step and tool without a
    round trip: a stop this process took is seen at once, one another worker took by a read
    every `POLL_S` beside the turn (on its own thread: the turn waits on it, C3b). `close`
    when the turn's steps are over."""

    def __init__(self, user_id: str, thread_id: str, since: Optional[datetime]) -> None:
        self._key = _key(user_id, thread_id)
        self._since = since
        self._seen = False
        self._over = threading.Event()
        threading.Thread(target=contextvars.copy_context().run, args=(self._poll,),
                         name="SandyStopWatch", daemon=True).start()

    def _poll(self) -> None:
        # The first read after one interval: a stop needs a moment to be pressed.
        while not self._over.wait(POLL_S):
            db = get_db()
            if db is None:
                return
            try:
                if _fresh(db[_COLL].find_one({"_id": self._key}), self._since):
                    self._seen = True
                    return
            except PyMongoError:
                logger.warning("[stops] the stop could not be read", exc_info=True)

    def __call__(self) -> bool:
        if self._seen:
            return True
        with _heard_lock:
            at = _heard.get(self._key)
        return at is not None and _fresh({"at": at}, self._since)

    def close(self) -> None:
        self._over.set()


def take(user_id: str, thread_id: str, since: Optional[datetime] = None) -> Optional[str]:
    """What was shown before the stop, once (the request is used up), or None."""
    db = get_db()
    if db is None:
        return None
    key = _key(user_id, thread_id)
    with _heard_lock:
        # One made before this turn began is another turn's, still to be seen by it: his quick new
        # message can end before the reply he stopped does.
        if _fresh({"at": _heard.get(key)}, since):
            del _heard[key]
    if since is None:
        doc = db[_COLL].find_one_and_delete({"_id": key})
    else:
        doc = db[_COLL].find_one_and_delete({"_id": key, "at": {"$gte": _grain(since)}})
    return str(doc.get("partial") or "") if _fresh(doc, since) else None


def cut(partial: str) -> str:
    """The reply as memory keeps it: what was shown, then the note."""
    return (partial.strip() + "\n" + CUT_NOTE).strip()

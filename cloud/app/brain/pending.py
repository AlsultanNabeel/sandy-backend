"""A held action across turns: its lifecycle, and where it waits (`sandy_pending_state`).

What cannot come back (a whole table, a list emptied, more than five rows deleted, a form sent) asks «متأكد؟» and waits for
the next turn. The dict carries ``expires_at`` and ``consumed_at``; `live` is the only judge of whether it still holds.
The document id bakes in the tenant (``<chat_id>:<thread_id>``): ``thread_id`` is
client-supplied and may be guessable ("default"), so it can never be the only key.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from pymongo.errors import DuplicateKeyError

from app.utils.time import USER_TZ

logger = logging.getLogger(__name__)

TTL_MINUTES = 10
_COLL = "sandy_pending_state"


def create(payload: Dict[str, Any]) -> Dict[str, Any]:
    # Counted on the universal clock: ten minutes added to a wall time inside the hour a clock
    # goes back land on its first pass, and the hold was dead the moment it was made.
    now = datetime.now(timezone.utc)
    return {**payload, "created_at": now.isoformat(),
            "expires_at": (now + timedelta(minutes=TTL_MINUTES)).isoformat(),
            "nonce": uuid4().hex, "consumed_at": ""}


def live(pending: Optional[Dict[str, Any]]) -> bool:
    """Not consumed and not expired."""
    if not isinstance(pending, dict) or pending.get("consumed_at"):
        return False
    try:
        expires = datetime.fromisoformat(str(pending.get("expires_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return False
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=USER_TZ)
    return expires > datetime.now(USER_TZ)


def _key(chat_id: str, thread_id: str) -> str:
    return f"{chat_id}:{thread_id}"


# What `load` hands back when the read itself failed: nothing to answer (`live` is False), and not
# «nothing waits» either, so the turn's save leaves what is there.
UNREAD: Dict[str, Any] = {"nonce": "unread"}


def load(thread_id: str, chat_id: str, mongo_db) -> Optional[Dict[str, Any]]:
    """The raw pending dict for this user's thread, or None; `UNREAD` when it could not be read."""
    if mongo_db is None or not thread_id or not chat_id:
        return None
    try:
        doc = mongo_db[_COLL].find_one({"_id": _key(chat_id, thread_id), "chat_id": chat_id})
        return doc.get("pending") if doc else None
    except Exception as exc:  # noqa: BLE001 — external call edge (Mongo)
        logger.warning("[pending] load failed: %s", exc)
        return UNREAD


def waiting(chat_id: str, mongo_db, limit: int = 20) -> List[Tuple[str, Dict[str, Any]]]:
    """Every live held question of this account, in all its conversations: (thread, pending),
    the newest first (the hub)."""
    if mongo_db is None or not chat_id:
        return []
    prefix = _key(chat_id, "")
    # By the key each row has (`chat_id:` then the thread, and `;` is the next sign after `:`):
    # the `_id` index serves it, no other is needed.
    mine = {"_id": {"$gte": prefix, "$lt": f"{chat_id};"}, "chat_id": chat_id}
    rows = mongo_db[_COLL].find(mine).sort("updated_at", -1).limit(limit * 2)
    return [(str(r["_id"])[len(prefix):], r["pending"]) for r in rows
            if str(r["_id"]).startswith(prefix) and live(r.get("pending"))][:limit]


def claim(thread_id: str, chat_id: str, mongo_db, nonce: str) -> Optional[Dict[str, Any]]:
    """The held question of this thread, taken to be answered once: only while it is live and
    its nonce is ``nonce``. None when it is gone, answered already, or another one."""
    if mongo_db is None or not thread_id or not chat_id or not nonce:
        return None
    key = _key(chat_id, thread_id)
    doc = mongo_db[_COLL].find_one({"_id": key, "chat_id": chat_id})
    held = (doc or {}).get("pending")
    if not live(held) or held.get("nonce") != nonce:
        return None
    taken = mongo_db[_COLL].update_one(
        {"_id": key, "chat_id": chat_id, "pending.nonce": nonce, "pending.consumed_at": ""},
        {"$set": {"pending.consumed_at": datetime.now(timezone.utc).isoformat()}})
    return held if taken.modified_count else None


def save(thread_id: str, chat_id: str, mongo_db, pending: Optional[Dict[str, Any]],
         seen: Optional[Dict[str, Any]]) -> None:
    """Keep what waits after a turn (None: nothing), over ``seen``, what the turn had read. A
    question another turn, the hub or a fill left there meanwhile is never lost to it, nor one
    answered meanwhile brought back: `_after` settles the two."""
    if mongo_db is None or not thread_id or not chat_id:
        return
    key = _key(chat_id, thread_id)
    coll = mongo_db[_COLL]
    try:
        for _ in range(4):                     # written over by another between the read and the write
            now = (coll.find_one({"_id": key}) or {}).get("pending")
            new = _after(now, pending, seen)
            if new is now:
                return
            still = {"_id": key, "pending.nonce": now.get("nonce"), "pending.consumed_at": now.get("consumed_at", ""),
                     "pending.asked_again": now.get("asked_again")} if now else {"_id": key, "pending": None}
            if new is None:
                if coll.delete_one(still).deleted_count:
                    return
                continue
            try:
                done = coll.update_one(still, {"$set": {
                    "chat_id": chat_id, "pending": new, "updated_at": datetime.now(timezone.utc)}}, upsert=not now)
            except DuplicateKeyError:
                continue
            if done.matched_count or done.upserted_id is not None:
                return
        logger.warning("[pending] not saved: it kept changing under this turn")
    except Exception as exc:  # noqa: BLE001 — external call edge (Mongo)
        logger.warning("[pending] save failed: %s", exc)


def _after(now: Optional[Dict[str, Any]], new: Optional[Dict[str, Any]],
           seen: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """What stays: ``now`` is there, a turn that had read ``seen`` leaves ``new``."""
    from app.brain import confirm
    had, there, mine = ((p or {}).get("nonce") for p in (seen, now, new))
    if there == had:
        # Nothing else touched it. Asked again, but answered elsewhere since: it stays answered.
        return now if new is not None and mine == had and now and now.get("consumed_at") else new
    if new is None or mine == had:
        return now                             # another question came, or this one is gone: not ours to touch
    # Two questions: the one just asked first, the other after it.
    return confirm.then(new, now) if live(now) and mine != there else new

"""Listening mode's sessions (phase eight): what was heard, as text, until it is saved or dropped.

A session is a `sandy_listen` row under its user (`scoped`):
{status (open | ended | saved | discarded), channel (robot | app), started_at, ended_at,
heard_at, listened_s, segments [{n, at, text}], lang, digest, note_id, tasks_added,
updated_at, expire_at}. A segment is one transcribed batch, a line per sentence, in the
order of its number `n` (batches may come back out of order). The words are encrypted
(`encrypt_field`, plain only with no `SANDY_LTM_KEY`, which production refuses to start
without), and so is the summary kept for the note and the tasks (`digest`). The audio is
never kept. An ended session goes thirty days after it ended (a TTL on `expire_at`), a
discarded one at once.

A session a call left open (the server restarted mid-call) is closed and saved by the
minute's tick once nothing was written to it for `STALE_MIN` minutes (`finish_stale`).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo import ReturnDocument
from pymongo.errors import PyMongoError

from app.blocks._base import new_id
from app.db import get_db
from app.utils.ltm_crypto import decrypt_field, encrypt_field
from app.utils.tenant_db import scoped
from app.utils.user_profiles import active_user_profile_context

logger = logging.getLogger(__name__)

COLLECTION = "sandy_listen"
SWITCH = "listen"
OPEN, ENDED, SAVED, DISCARDED = "open", "ended", "saved", "discarded"
KEPT_DAYS = 30
STALE_MIN = 15


def init_listen_store(mongo_db) -> None:
    if mongo_db is None:
        return
    try:
        coll = mongo_db[COLLECTION]
        coll.create_index([("user_id", 1), ("status", 1), ("updated_at", -1)], background=True)
        coll.create_index("expire_at", expireAfterSeconds=0, background=True)
        coll.create_index([("status", 1), ("updated_at", 1)], background=True)
    except PyMongoError as exc:  # one index never stops the boot
        logger.warning("[listen] index skipped: %s", exc)


def offered(user_id: str) -> bool:
    from app.utils import flags
    return bool(user_id) and flags.on(SWITCH, user_id)


def _coll():
    return scoped(get_db(), COLLECTION)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def open_session(channel: str, language: str) -> str:
    """A new open session's id, or "" with no tenant."""
    coll = _coll()
    if coll is None:
        return ""
    now = _now()
    sid = new_id()
    coll.insert_one({"_id": sid, "status": OPEN, "channel": channel, "lang": language,
                     "started_at": now, "heard_at": None, "listened_s": 0.0, "segments": [],
                     "updated_at": now})
    return sid


def reopen(listen_id: str) -> bool:
    """«Go on listening»: an ended session of his opens again (its clock of thirty days stops)."""
    coll = _coll()
    if coll is None or not listen_id:
        return False
    res = coll.update_one({"_id": listen_id, "status": ENDED},
                          {"$set": {"status": OPEN, "updated_at": _now()},
                           "$unset": {"expire_at": "", "ended_at": ""}})
    return res.matched_count > 0


def append(listen_id: str, n: int, lines: List[str]) -> bool:
    """Batch ``n``'s lines, once (a batch written twice is kept once); also one that came as the
    session ended."""
    coll = _coll()
    if coll is None or not listen_id:
        return False
    text = "\n".join(line for line in lines if line)
    now = _now()
    update: Dict[str, Any] = {"$set": {"updated_at": now}}
    if text:
        update["$push"] = {"segments": {"n": int(n), "at": now, "text": encrypt_field(text)}}
        update["$set"]["heard_at"] = now
    res = coll.update_one({"_id": listen_id, "status": {"$in": [OPEN, ENDED]},
                           "segments.n": {"$ne": int(n)}}, update)
    return res.matched_count > 0


def end(listen_id: str, listened_s: float) -> bool:
    """Open → ended; its thirty days start."""
    coll = _coll()
    if coll is None or not listen_id:
        return False
    now = _now()
    res = coll.update_one({"_id": listen_id, "status": OPEN},
                          {"$set": {"status": ENDED, "ended_at": now, "updated_at": now,
                                    "expire_at": now + timedelta(days=KEPT_DAYS)},
                           "$inc": {"listened_s": max(0.0, float(listened_s))}})
    return res.matched_count > 0


def get(listen_id: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None or not listen_id:
        return None
    return coll.find_one({"_id": listen_id})


def latest(statuses=(ENDED,)) -> Optional[Dict[str, Any]]:
    """His newest session in one of ``statuses``."""
    coll = _coll()
    if coll is None:
        return None
    rows = list(coll.find({"status": {"$in": list(statuses)}}).sort("started_at", -1).limit(1))
    return rows[0] if rows else None


# How many of his sessions the app's page lists; they go thirty days after they end anyway.
RECENT_SHOWN = 30


def recent(limit: int = RECENT_SHOWN) -> List[Dict[str, Any]]:
    """His ended and saved sessions, newest first, for the app's page (`api/listen_api`)."""
    coll = _coll()
    if coll is None:
        return []
    return list(coll.find({"status": {"$in": [ENDED, SAVED]}}).sort("started_at", -1)
                .limit(max(1, min(int(limit), RECENT_SHOWN))))


def lines(row: Optional[Dict[str, Any]]) -> List[str]:
    """The session's words for its owner, a line per sentence, in the order they were said."""
    out: List[str] = []
    for seg in sorted((row or {}).get("segments") or [], key=lambda s: s.get("n", 0)):
        out += [x for x in decrypt_field(seg.get("text") or "").split("\n") if x.strip()]
    return out


def keep_digest(listen_id: str, digest: Dict[str, Any]) -> None:
    coll = _coll()
    if coll is not None:
        coll.update_one({"_id": listen_id}, {"$set": {
            "digest": encrypt_field(json.dumps(digest, ensure_ascii=False)), "updated_at": _now()}})


def digest(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    raw = (row or {}).get("digest")
    if not raw:
        return None
    try:
        return json.loads(decrypt_field(raw))
    except ValueError:
        logger.warning("[listen] the summary of %s cannot be read", (row or {}).get("_id"))
        return None


def mark_saved(listen_id: str, note_id: str) -> Optional[Dict[str, Any]]:
    """Ended (or still open) → saved, its note named; the row as it is now. A session already
    saved keeps its first note."""
    coll = _coll()
    if coll is None:
        return None
    return coll.find_one_and_update(
        {"_id": listen_id, "status": {"$in": [OPEN, ENDED]}},
        {"$set": {"status": SAVED, "note_id": note_id, "updated_at": _now()}},
        return_document=ReturnDocument.AFTER)


def mark_tasks_added(listen_id: str, which: List[int]) -> None:
    coll = _coll()
    if coll is not None:
        coll.update_one({"_id": listen_id}, {"$addToSet": {"tasks_added": {"$each": which}}})


def discard(listen_id: str) -> bool:
    """«Don't keep it»: the words are gone at once, the row with them."""
    coll = _coll()
    if coll is None or not listen_id:
        return False
    now = _now()
    res = coll.update_one({"_id": listen_id, "status": {"$in": [OPEN, ENDED, SAVED]}},
                          {"$set": {"status": DISCARDED, "segments": [], "updated_at": now,
                                    "expire_at": now},
                           "$unset": {"digest": ""}})
    return res.matched_count > 0


def owner_profile(uid: str) -> Dict[str, Any]:
    return {"chat_id": uid, "user_id": uid, "name": "", "relation": "user",
            "tone": "casual", "permissions": "all"}


def finish(user_id: str, listen_id: str, listened_s: float = 0.0) -> None:
    """A session the call left (it ended, or nothing was said for ten minutes): ended, then
    saved as a note with its summary and suggested tasks, none of them added. Runs in the
    background (`submit_background`) under its owner."""
    from app.brain import lang, tools_listen
    with active_user_profile_context(owner_profile(user_id)):
        end(listen_id, listened_s)
        row = get(listen_id)
        if row is None or row.get("status") != ENDED:
            return
        with lang.using(row.get("lang") or lang.for_user(user_id)):
            out = tools_listen.save_session(row, summary=True)
        logger.info("[listen] session %s of %s kept by itself: %s", listen_id, user_id,
                    "saved" if out.get("ok") else out.get("error"))


def finish_stale(mongo_db, now: Optional[datetime] = None) -> int:
    """Sessions left open by a call that never closed them (a restart mid-call), saved."""
    if mongo_db is None:
        return 0
    cutoff = (now or _now()) - timedelta(minutes=STALE_MIN)
    done = 0
    try:
        # Raw cross-tenant read: only the ids leave it, each saved under its own user.
        stale = list(mongo_db[COLLECTION].find({"status": OPEN, "updated_at": {"$lt": cutoff}},
                                               {"_id": 1, "user_id": 1}).limit(50))
    except PyMongoError as exc:
        logger.warning("[listen] stale sessions not read: %s", exc)
        return 0
    for row in stale:
        try:
            finish(str(row.get("user_id") or ""), str(row["_id"]))
            done += 1
        except (PyMongoError, OSError, RuntimeError, ValueError) as exc:   # one never stops the tick
            logger.warning("[listen] stale session %s not kept: %s", row.get("_id"), exc)
    return done

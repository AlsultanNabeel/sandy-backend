"""A conversation's lines, one document each: the one place that reads and writes them.

Collection `conversation_messages`: {user_id, conversation_id, seq, role, text, ts, ...}, `seq`
from the conversation's `msg_seq` (1, 2, 3…), so a thread keeps the order it was written in. A
user line is unique by its `client_msg_id` in the conversation, her reply by its `reply_to`.

Before this the lines were an array, `messages`, in the conversation's own document, and a long
thread reached Mongo's 16 MB cap. `scripts/migrate_conversation_lines.py` moves such a thread:
its n old lines take the numbers -n .. -1. Until it is moved it is read from the array under
those same numbers, so nothing looks lost, and what changes in it changes there. While a
conversation has the array, the array is the truth for every number below zero: a move that
stopped half way shows nothing twice. Reading never moves anything. Once the script says that
no conversation is in the old form, the array's half of this file can go.
"""
from __future__ import annotations

import logging
import threading
from datetime import datetime, timezone
from typing import Any, List, Optional

from pymongo import ReturnDocument

from app.utils.tenant_db import ScopedCollection, scoped
from app.utils.text_query import contains
from app.utils.user_profiles import active_user_profile_context

logger = logging.getLogger(__name__)

LINES = "conversation_messages"
# The line's own id, by who said it: each is in its conversation once.
NAMES = ("client_msg_id", "reply_to")

_index_lock = threading.Lock()
# id(db) -> db; holding the handle stops its id being recycled (tests build many).
_indexes_ready: dict = {}


def scoped_for(mongo_db, uid: str, name: str) -> Optional[ScopedCollection]:
    """scoped() for a route's caller; bump=False (threads and turns feed no cached persona)."""
    with active_user_profile_context({"chat_id": uid}):
        return scoped(mongo_db, name, bump=False)


def make_indexes(raw) -> None:
    raw.create_index([("user_id", 1), ("conversation_id", 1), ("seq", 1)],
                     unique=True, name="user_conv_seq_unique")
    # A line sent twice, by the app and by the server or on «أعد المحاولة», is refused in the
    # same write that would keep it twice.
    raw.create_index([("user_id", 1), ("conversation_id", 1), ("client_msg_id", 1)],
                     unique=True, partialFilterExpression={"client_msg_id": {"$exists": True}},
                     name="user_conv_client_msg_unique")
    raw.create_index([("user_id", 1), ("conversation_id", 1), ("reply_to", 1)],
                     unique=True, partialFilterExpression={"reply_to": {"$exists": True}},
                     name="user_conv_reply_to_unique")
    raw.create_index([("user_id", 1), ("conversation_id", 1), ("progress", 1)],
                     partialFilterExpression={"progress": {"$exists": True}},
                     name="user_conv_progress")


def _lines(mongo_db, uid: str) -> ScopedCollection:
    if _indexes_ready.get(id(mongo_db)) is not mongo_db:
        with _index_lock:
            if _indexes_ready.get(id(mongo_db)) is not mongo_db:
                try:
                    make_indexes(mongo_db[LINES])   # on the raw handle (tenant_db's rule)
                    _indexes_ready[id(mongo_db)] = mongo_db
                except Exception:  # noqa: BLE001, retried on the next call
                    logger.warning("[chat_lines] index creation failed", exc_info=True)
    return scoped_for(mongo_db, uid, LINES)


def _threads(mongo_db, uid: str) -> ScopedCollection:
    return scoped_for(mongo_db, uid, "conversations")


def newest(mongo_db, uid: str, cid: str, limit: int, before: Optional[int] = None) -> List[dict]:
    """The conversation's last `limit` lines, older than the number `before` when it is given,
    oldest first. A line still in the array has no `_id`."""
    query: dict = {"conversation_id": cid}
    if before is not None:
        query["seq"] = {"$lt": before}
    rows = list(_lines(mongo_db, uid).find(query, {"user_id": 0, "conversation_id": 0})
                .sort("seq", -1).limit(limit))[::-1]
    if len(rows) == limit and rows[0]["seq"] > 0:
        return rows
    skip = max(0, -before) if before is not None and before < 0 else 0
    d = _threads(mongo_db, uid).find_one({"_id": cid, "messages.0": {"$exists": True}},
                                         {"messages": {"$slice": -(limit + skip)}})
    if d is None:
        return rows
    old = d["messages"]
    old = [{**line, "seq": i - len(old)} for i, line in enumerate(old)]
    return ([r for r in old if before is None or r["seq"] < before]
            + [r for r in rows if r["seq"] > 0])[-limit:]


def add(mongo_db, uid: str, cid: str, line: dict, **fields: Any) -> Optional[dict]:
    """Keep `line` as the conversation's next, and set `fields` on the conversation. Returns the
    conversation as it is after, None when it is not his (or just deleted). DuplicateKeyError
    when the line's own id is in the conversation already."""
    d = _threads(mongo_db, uid).find_one_and_update(
        {"_id": cid}, {"$inc": {"msg_seq": 1}, "$set": {"updated_at": _now(), **fields}},
        projection={"msg_seq": 1}, return_document=ReturnDocument.AFTER)
    if d is not None:
        _lines(mongo_db, uid).insert_one({**line, "conversation_id": cid, "seq": d["msg_seq"]})
    return d


def has(mongo_db, uid: str, cid: str, name: str, value: str) -> bool:
    """Whether the line whose `name` (one of `NAMES`) is `value` is in the conversation."""
    return (_threads(mongo_db, uid).find_one({"_id": cid, f"messages.{name}": value}, {"_id": 1})
            or _lines(mongo_db, uid).find_one({"conversation_id": cid, name: value}, {"_id": 1})) is not None


def change(mongo_db, uid: str, cid: str, name: str, value: str, fields: dict, drop: tuple = ()) -> bool:
    """Set `fields` on the line whose `name` is `value` and take `drop` off it; False when there
    is no such line."""
    def ops(prefix: str) -> dict:
        out = {"$set": {prefix + k: v for k, v in fields.items()}}
        if drop:
            out["$unset"] = {prefix + k: "" for k in drop}
        return out
    in_array = ops("messages.$.")
    in_array["$set"]["updated_at"] = _now()     # a move under way sees that the array changed
    if _threads(mongo_db, uid).update_one({"_id": cid, f"messages.{name}": value}, in_array).matched_count:
        return True
    return bool(_lines(mongo_db, uid).update_one({"conversation_id": cid, name: value}, ops("")).matched_count)


def take_out(mongo_db, uid: str, cid: str, name: str, value: str) -> None:
    """The lines whose `name` is `value`, gone."""
    _threads(mongo_db, uid).update_one({"_id": cid, f"messages.{name}": value},
                                       {"$pull": {"messages": {name: value}}, "$set": {"updated_at": _now()}})
    _lines(mongo_db, uid).delete_many({"conversation_id": cid, name: value})


def drop_last(mongo_db, uid: str, cid: str, rows: List[dict]) -> None:
    """`rows`, the conversation's last lines as `newest` gave them, gone."""
    kept_apart = [r["_id"] for r in rows if "_id" in r]
    if kept_apart:
        _lines(mongo_db, uid).delete_many({"_id": {"$in": kept_apart}})
    for _ in range(len(rows) - len(kept_apart)):
        _threads(mongo_db, uid).update_one({"_id": cid, "messages.0": {"$exists": True}},
                                           {"$pop": {"messages": 1}, "$set": {"updated_at": _now()}})


def delete_all(mongo_db, uid: str, cid: str) -> None:
    """A deleted conversation's lines (those in the array went with it)."""
    _lines(mongo_db, uid).delete_many({"conversation_id": cid})


def first_matches(mongo_db, uid: str, q: str) -> dict:
    """{conversation id: its first line with `q` in it}, of the lines kept apart."""
    return {r["_id"]: r["text"] or "" for r in _lines(mongo_db, uid).aggregate([
        {"$match": contains("text", q)},
        {"$sort": {"conversation_id": 1, "seq": 1}},
        {"$group": {"_id": "$conversation_id", "text": {"$first": "$text"}}},
    ])}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()

"""What was changed in the blocks, kept seven days so it can be put back (`sandy_changes`).

Every delete keeps the row as it was, wherever it came from (Sandy, the app's screens):
the row leaves its list at once and waits here, marked deleted, until the TTL index takes
it after `KEEP_DAYS`. While Sandy's turn runs (chat, or a call's tool), its adds and edits
are kept too, with the turn they belong to (`recording`). That is what «تراجعي»، «لا
رجّعيه»، «رجّعي الحليب» undo, any number of messages later and more than one at a time
(`brain.tools_blocks.undo`), and the app's «تراجع» button after a reply (`POST /api/undo`).

Each row: {_id, user_id, at, turn, op: created|updated|deleted, coll, row, before, set, label,
undone_at, undone_in, after}. ``before`` is the row as it was (no vector, no tenant); ``set`` is what an edit's
fields became, so only they go back (`_base._put_fields`); ``label`` names it. Once undone,
``undone_in`` is the turn that undid it and ``after`` the row as undo found it, which is what
«لا، رجّعيهم» after an undo puts back (`redo`). A block's row is
written in the same transaction as the change it puts back (`_base.write`).
"""

from __future__ import annotations

import itertools
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import timedelta
from typing import Any, Dict, Iterator, List, Optional

from pymongo.errors import PyMongoError

from app.blocks import _base

logger = logging.getLogger(__name__)

CHANGES = "sandy_changes"
KEEP_DAYS = 7
RECENT = 200

_turn: ContextVar[Optional[str]] = ContextVar("blocks_change_turn", default=None)


def init_changes_store(mongo_db) -> None:
    raw = mongo_db[CHANGES]
    for keys, opts in (([("user_id", 1), ("at", -1)], {"name": "user_at"}),
                       ([("user_id", 1), ("turn", 1)], {"name": "user_turn"}),
                       ([("at", 1)], {"name": "at_ttl",
                                      "expireAfterSeconds": KEEP_DAYS * 86400})):
        try:
            raw.create_index(keys, **opts)
        except PyMongoError as exc:  # one index failing never skips the rest
            logger.warning("[changes] index %s failed: %s", opts["name"], exc)


@contextmanager
def recording(turn: str) -> Iterator[str]:
    """Inside it, every block write is kept under ``turn`` (one reply, or one tool of a call)."""
    token = _turn.set(turn)
    try:
        yield turn
    finally:
        _turn.reset(token)


def current_turn() -> Optional[str]:
    return _turn.get()


# Two writes in the same millisecond keep their order: `_id` is random, so a tie on `at` came back
# either way round and undo put the older one back last (the people test failed one run in three).
_SEQ = itertools.count()


def keep(change: Dict[str, Any], session=None) -> None:
    """Keep one write (`_base._change`): a delete always, an add or an edit while a turn is
    recorded. Raises as the database does: in a transaction, the write goes with it."""
    keep_many([change], session=session)


def keep_many(made: List[Dict[str, Any]], session=None) -> None:
    """`keep` for the writes of one change, all of one kind."""
    turn = _turn.get()
    if not made or (turn is None and made[0]["op"] != "deleted"):
        return
    coll = _base.coll(CHANGES)
    if coll is None:
        return
    coll.insert_many([{"_id": _base.new_id(), "at": _base.now(), "turn": turn or _base.new_id(),
                       "op": c["op"], "coll": c["coll"], "row": c["id"],
                       "before": c["before"], **({"set": c["set"]} if "set" in c else {}),
                       "label": c["text"], "undone_at": None, "seq": next(_SEQ)} for c in made],
                     session=session)


def recent() -> List[Dict[str, Any]]:
    """The last changes not yet undone, newest first."""
    return _left({}, RECENT)


def of_turn(turn: str) -> List[Dict[str, Any]]:
    """A turn's changes not yet undone, newest first, however many."""
    return _left({"turn": turn}, 0)


def _left(query: Dict[str, Any], limit: int) -> List[Dict[str, Any]]:
    coll = _base.coll(CHANGES)
    if coll is None:
        return []
    since = _base.now() - timedelta(days=KEEP_DAYS)
    return list(coll.find({**query, "undone_at": None, "at": {"$gte": since}})
                .sort([("at", -1), ("seq", -1), ("_id", -1)]).limit(limit))


def undone() -> List[Dict[str, Any]]:
    """The last changes an undo took back and that can be made again, the last undone first."""
    coll = _base.coll(CHANGES)
    if coll is None:
        return []
    since = _base.now() - timedelta(days=KEEP_DAYS)
    return list(coll.find({"undone_at": {"$gte": since}, "undone_in": {"$exists": True}})
                .sort([("undone_at", -1), ("at", 1), ("seq", 1)]).limit(RECENT))


def _as_they_are(picked: List[Dict[str, Any]]) -> Dict[Any, Dict[str, Any]]:
    """The rows ``picked`` names as they are now, by (collection, id), as `before` keeps one: no
    tenant, no vector. A row that is gone is not in it."""
    ids: Dict[str, List[str]] = {}
    for c in picked:
        ids.setdefault(c["coll"], []).append(c["row"])
    return {(name, row["_id"]): {k: v for k, v in row.items() if k not in ("user_id", "embedding")}
            for name, wanted in ids.items() if _base.coll(name) is not None
            for row in _base.coll(name).find({"_id": {"$in": wanted}})}


def undo(picked: List[Dict[str, Any]], for_good: bool = False) -> int:
    """Puts ``picked`` back (newest first, as `recent` gives them): a deleted row comes back
    as it was, same id, text, dates, reminder and place in its list; an edited one gets its
    old values; an added one goes. The count of rows put right."""
    if not picked:
        return 0
    effects = [{"op": c["op"], "coll": c["coll"], "id": c["row"], "before": c.get("before"), "set": c.get("set")}
               for c in reversed(picked)]
    after = _as_they_are([c for c in picked if c["op"] != "deleted"])
    done = _base.undo(effects)
    coll = _base.coll(CHANGES)
    if coll is not None:
        gone = {"undone_at": _base.now()}
        if not for_good:  # else `undone` does not offer it again
            gone["undone_in"] = _turn.get() or _base.new_id()
        coll.update_many({"_id": {"$in": [c["_id"] for c in picked]}}, {"$set": gone})
        for c in picked:
            if (c["coll"], c["row"]) in after:
                coll.update_one({"_id": c["_id"]}, {"$set": {"after": after[c["coll"], c["row"]]}})
    return done


def redo(picked: List[Dict[str, Any]]) -> int:
    """Makes ``picked`` again (as `undone` gives them), the oldest change first: what an undo took
    away is there again as it was, what it put back goes. They can be undone once more."""
    effects = []
    for c in picked:
        if c["op"] == "deleted":
            effects.append({"op": "created", "coll": c["coll"], "id": c["row"]})
        elif c.get("after"):
            again = {"op": "deleted" if c["op"] == "created" else "updated", "coll": c["coll"],
                     "id": c["row"], "before": c["after"]}
            if c["op"] == "updated" and c.get("set") is not None:
                # Only the fields the undo put back, and only where nobody changed them since.
                was = _base._flat(c.get("before"))
                again["set"] = [[k, was.get(k, _base._GONE)] for k, _new in c["set"]]
            effects.append(again)
    done = _base.undo(list(reversed(effects))) if effects else 0
    coll = _base.coll(CHANGES)
    if coll is not None and done:
        coll.update_many({"_id": {"$in": [c["_id"] for c in picked]}},
                         {"$set": {"undone_at": None}, "$unset": {"undone_in": "", "after": ""}})
    return done

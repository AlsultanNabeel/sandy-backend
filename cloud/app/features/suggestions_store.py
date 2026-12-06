"""What she offers to do on her own, from what he keeps asking (phase five, `routines` switch).

The night scan (`features/routines.py`) finds a request he made three times or more at a steady
beat and writes one row here per routine, with the ready call that would do it (`proposal`: an
existing tool and its arguments, never a new one). A row is `sandy_suggestions` under its user
(`scoped`), one per routine (a unique index on `(user_id, key)`):

  key        the routine's fingerprint      source   event | tool
  what       {name, args} that repeated     said     his words the last time (sealed), or None
  cadence    daily | weekly                 weekday  1..7 (Sunday first), weekly only
  at         "HH:MM" on his clock           seen     the last ten times it happened
  proposal   {tool, args}                   status   new | offered | accepted | refused | dropped | expired
  offers     [{at, channel}]                refusals how many times he said no
  made_id    what the yes made              created_at, answered_at
  expire_at  for new, offered and expired only (TTL, thirty days); dropped and accepted stay

Refused twice, or «never» once, is dropped for good: the row stays and the unique index keeps the
routine from being made again. Every channel offers through `offer`, and the daily cap is held
here, by small rows of the same collection (`slot:<uid>:<day>:<n>`, a unique `_id` each).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.blocks._base import new_id
from app.db import get_db
from app.utils import ltm_crypto
from app.utils.tenant_db import scoped

logger = logging.getLogger(__name__)

COLLECTION = "sandy_suggestions"
SWITCH = "routines"
SUGGESTIONS_A_DAY = 2
REFUSALS_TO_DROP = 2
OFFER_AGAIN_DAYS = 14
OFFERS_TO_EXPIRE = 3
KEEP_DAYS = 30
SEEN_KEPT = 10
NEW, OFFERED, ACCEPTED, REFUSED, DROPPED, EXPIRED = (
    "new", "offered", "accepted", "refused", "dropped", "expired")
# What may still come back: the rest are answered for good.
_OPEN = (NEW, OFFERED, REFUSED, EXPIRED)
SUGGESTION, SLOT = "suggestion", "slot"


def init_suggestions_store(mongo_db) -> None:
    if mongo_db is None:
        return
    for keys, extra in (([("user_id", 1), ("key", 1)], {"unique": True}),
                        ([("expire_at", 1)], {"expireAfterSeconds": 0})):
        try:
            mongo_db[COLLECTION].create_index(keys, background=True, **extra)
        except PyMongoError as exc:  # one index never stops the boot
            logger.warning("[suggestions] index %s skipped: %s", keys, exc)


def offered_to(user_id: str) -> bool:
    """Whether the `routines` switch is on for this account."""
    from app.utils import flags
    return bool(user_id) and flags.on(SWITCH, user_id)


def _coll():
    return scoped(get_db(), COLLECTION)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def _out(doc: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    if doc is None:
        return None
    row = {k: v for k, v in doc.items() if k not in ("_id", "user_id")}
    row["id"] = doc["_id"]
    return row


def get(suggestion_id: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None or not suggestion_id:
        return None
    return _out(coll.find_one({"_id": str(suggestion_id), "kind": SUGGESTION}))


def listed() -> List[Dict[str, Any]]:
    """Every suggestion of his, the newest first."""
    coll = _coll()
    if coll is None:
        return []
    return [_out(d) for d in coll.find({"kind": SUGGESTION}).sort("created_at", -1).limit(100)]


def _seen(old: List[Any], new: List[datetime]) -> List[datetime]:
    """The last ``SEEN_KEPT`` times, oldest first, each once."""
    every = {(_aware(t) or _now()).replace(microsecond=0) for t in [*old, *new]}
    return sorted(every)[-SEEN_KEPT:]


def note(routine: Dict[str, Any], proposal: Dict[str, Any], now: Optional[datetime] = None) -> bool:
    """The routine as a suggestion: a new row, or the one there with the times it happened since.
    True when a row was made. A dropped or accepted one is never made again."""
    coll = _coll()
    if coll is None:
        return False
    now = now or _now()
    found = coll.find_one({"key": routine["key"], "kind": SUGGESTION})
    if found is not None:
        if found.get("status") in _OPEN:
            change: Dict[str, Any] = {"seen": _seen(found.get("seen") or [], routine["seen"]),
                                      "cadence": routine["cadence"], "weekday": routine.get("weekday"),
                                      "at": routine["at"], "proposal": proposal}
            if found.get("status") == EXPIRED and _since(change["seen"], found.get("answered_at")) > 0:
                # It came back after he let three offers pass: a new routine, asked afresh.
                change.update(status=NEW, offers=[], expire_at=now + timedelta(days=KEEP_DAYS))
            coll.update_one({"_id": found["_id"]}, {"$set": change})
        return False
    said = routine.get("said")
    row = {"_id": new_id(), "kind": SUGGESTION, "key": routine["key"], "source": routine["source"],
           "what": routine["what"],
           "said": ltm_crypto.encrypt_field(said) if said else None,
           "cadence": routine["cadence"], "weekday": routine.get("weekday"), "at": routine["at"],
           "seen": _seen([], routine["seen"]), "proposal": proposal, "status": NEW, "offers": [],
           "refusals": 0, "made_id": None, "created_at": now, "answered_at": None,
           "expire_at": now + timedelta(days=KEEP_DAYS)}
    try:
        coll.insert_one(row)
    except DuplicateKeyError:  # the other worker made it first
        return False
    return True


def _since(seen: List[Any], at: Any) -> int:
    """How many of the times it happened came after ``at``."""
    at = _aware(at)
    return sum(1 for t in seen if at is None or (_aware(t) or at) > at)

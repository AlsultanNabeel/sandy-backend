"""LISTS block (sandy_items): anything you tick off.

{user_id, list, text, done, due, priority, data, created_at, done_at}
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Tuple

from app.blocks import _base, events
from app.blocks.kinds import LIST, KindError, holds, validate

logger = logging.getLogger(__name__)


REPEATS = ("daily", "weekly", "monthly")


def init_items_store(mongo_db) -> None:
    if mongo_db is None:
        return
    for keys in ([("user_id", 1), ("list", 1), ("done", 1), ("created_at", 1)],
                 [("user_id", 1), ("due", 1)]):
        try:
            mongo_db[_base.ITEMS].create_index(keys, background=True)
        except Exception as exc:  # noqa: BLE001 — one failed index must not skip the rest
            logger.warning("[blocks] items index %s skipped: %s", keys, exc)


_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def _check(data: Mapping[str, Any], before: Optional[Mapping[str, Any]] = None) -> None:
    """KindError for a field that could do nothing as it is: a repeat never come to, a ninth day of the
    week. Only what changes is looked at, so a row from before is still his to edit."""
    was = before or {}
    for key, value in data.items():
        if value in (None, "") or value == was.get(key):
            continue
        if key == "repeat" and value not in REPEATS:
            raise KindError(f"repeat of an item is one of {'|'.join(REPEATS)}; any other repeat is a reminder's "
                            "(schedule, with recurrence)")
        if key == "days" and not all(isinstance(d, int) and 1 <= d <= 7 for d in value):
            raise KindError("days are numbers from 1 (Sunday) to 7 (Saturday)")
        if key == "time" and not _TIME.fullmatch(str(value)):
            raise KindError("time is HH:MM, from 00:00 to 23:59")
        if key == "qty" and not 0 <= value < 1e6:
            raise KindError("qty is a number above 0")


def add(list_name: str, text: str, data: Optional[Mapping[str, Any]] = None, *,
        done: bool = False, due: Optional[datetime] = None, priority: str = "",
        created_at: Optional[datetime] = None, done_at: Optional[datetime] = None,
        doc_id: Optional[str] = None) -> str:
    """New item id, or "" with no tenant. Bad list/data raises KindError."""
    clean = validate(LIST, list_name, data)
    _check(clean)
    coll = _base.coll(_base.ITEMS)
    if coll is None:
        return ""
    done = bool(done)
    doc = {
        "_id": doc_id or _base.new_id(),
        "list": list_name,
        "text": str(text or "").strip(),
        "done": done,
        "due": due,
        "priority": str(priority or "").strip(),
        "data": clean,
        "created_at": created_at or _base.now(),
        "done_at": (done_at or _base.now()) if done else None,
        # Where it came in (chat, voice, robot, app, system): the app's «where it came from».
        "source": events.current_source(),
    }
    _base.write("created", _base.ITEMS, doc["_id"], coll,
                lambda s: coll.insert_one(doc, session=s), created=doc, text=doc["text"])
    return doc["_id"]


def get(item_id: str) -> Optional[Dict[str, Any]]:
    coll = _base.coll(_base.ITEMS)
    if coll is None or not item_id:
        return None
    return _base.out(coll.find_one({"_id": item_id}))


_UNSET = object()


# The last «done»s of a repeating task kept by their id, against one sent twice.
TICKS_KEPT = 8


def _day(due: Any) -> Optional[int]:
    """The day of the month ``due`` is on, on his clock."""
    from app.utils.time import USER_TZ
    if not isinstance(due, datetime):
        return None
    return (due if due.tzinfo else due.replace(tzinfo=timezone.utc)).astimezone(USER_TZ).day


def next_due(due: Optional[datetime], rule: str, now: Optional[datetime] = None,
             day: Optional[int] = None) -> datetime:
    """The first time after now that the repeat lands on, counted from ``due``
    (from now when there was none), in the user's zone so the hour stays put. ``day`` is a
    monthly one's own day (the 31st), which a short month moves for that month only."""
    from dateutil.relativedelta import relativedelta

    from app.utils.time import USER_TZ

    step = {"daily": relativedelta(days=1), "weekly": relativedelta(weeks=1),
            "monthly": relativedelta(months=1, day=day)}[rule]
    now = (now or _base.now()).astimezone(USER_TZ)
    if isinstance(due, datetime):
        at = (due if due.tzinfo else due.replace(tzinfo=timezone.utc)).astimezone(USER_TZ)
    else:
        at = now
    at += step
    while at <= now:
        at += step
    return at.astimezone(timezone.utc)


def update(item_id: str, *, text: Optional[str] = None, done: Optional[bool] = None,
           due: Any = _UNSET, priority: Optional[str] = None,
           data: Optional[Mapping[str, Any]] = None, list_name: Optional[str] = None,
           tick: str = "") -> bool:
    """Change fields; ``due=None`` clears it; ``list_name`` moves it to another list.
    ``tick`` names one «done» (a tap, a turn): sent again it never moves a repeating task a
    second time on. True when the item exists."""
    coll = _base.coll(_base.ITEMS)
    if coll is None or not item_id:
        return False
    current = coll.find_one({"_id": item_id}, {"list": 1, "done": 1, "due": 1, "data": 1, "ticks": 1,
                                               "month_day": 1})
    if current is None:
        return False
    changes: Dict[str, Any] = {}
    if text is not None:
        changes["text"] = str(text).strip()
    rule = ((data if data is not None else current.get("data")) or {}).get("repeat")
    if done and rule in REPEATS:
        ticks = list(current.get("ticks") or [])
        if tick and tick in ticks:
            return True
        # A repeating task is never closed: done moves it to its next time, and is kept as done
        # now (`done_at`, `events`).
        day = (current.get("month_day") or _day(current.get("due"))) if rule == "monthly" else None
        changes.update(due=next_due(current.get("due"), rule, day=day), done_at=_base.now(), month_day=day,
                       **({"ticks": [*ticks[1 - TICKS_KEPT:], tick]} if tick else {}))
        done = None
    if done is not None:
        changes["done"] = bool(done)
        if not (done and current.get("done")):    # done already: when it was done stays
            changes["done_at"] = _base.now() if done else None
        if not done:
            changes["hidden_at"] = None           # open again: shown again
    if due is not _UNSET and "due" not in changes:
        changes.update(due=due, month_day=None)      # his own date: a monthly one repeats on its day
    if priority is not None:
        changes["priority"] = str(priority).strip()
    target = list_name or current["list"]
    if list_name and list_name != current["list"]:
        # Its fields are checked against the list it goes to; what it carried and that list has no
        # place for stays behind.
        changes["list"] = list_name
        given = data if data is not None else holds(LIST, list_name, current.get("data"))[0]
        changes["data"] = validate(LIST, list_name, given)
    elif data is not None:
        changes["data"] = validate(LIST, target, data)
    _check(changes.get("data") or {}, current.get("data"))
    if changes:
        # The same tick on its way twice at once: the second finds it kept, and changes nothing.
        mine = {"_id": item_id, **({"ticks": {"$ne": tick}} if "ticks" in changes else {})}
        _base.write("updated", _base.ITEMS, item_id, coll,
                    lambda s: coll.update_one(mine, {"$set": changes}, session=s))
    return True


def hide_done(list_name: str) -> int:
    """«فضّي اللي تمّ»: the list's done items hidden now, kept with when they were done (what
    he bought this month still reads them). How many were hidden."""
    coll = _base.coll(_base.ITEMS)
    if coll is None or not list_name:
        return 0
    at = _base.now()

    def hide(session) -> int:
        rows = list(coll.find({"list": list_name, "done": True, "hidden_at": None}, {"_id": 1},
                              session=session))
        for row in rows:
            _base.write("updated", _base.ITEMS, row["_id"], coll,
                        lambda s, i=row["_id"]: coll.update_one({"_id": i}, {"$set": {"hidden_at": at}},
                                                                session=s))
        return len(rows)
    # All of them or none.
    return _base.together(coll, hide)


def delete(item_id: str) -> bool:
    coll = _base.coll(_base.ITEMS)
    if coll is None or not item_id:
        return False
    return _base.write("deleted", _base.ITEMS, item_id, coll,
                       lambda s: coll.delete_one({"_id": item_id}, session=s).deleted_count > 0)


def touched_between(start: datetime, end: datetime, *, limit: int = 200) -> List[Dict[str, Any]]:
    """Items added or done in [start, end), newest first: what a summary of a period reads.
    Matched in the database, so a long list's old rows do not crowd out the period's."""
    coll = _base.coll(_base.ITEMS)
    if coll is None:
        return []
    rng = _base.range_filter(start, end)
    query = {"$or": [{"created_at": rng}, {"done_at": rng}]}
    cursor = coll.find(query).sort("created_at", -1).limit(_base.clamp(limit))
    return [_base.out(d) for d in cursor]


# A done item stays in its list, shown this long after it was done (then only by its date).
SHOWN_DONE_DAYS = 7


def _visible(now: datetime) -> Dict[str, Any]:
    """What a list shows: the open items, and the done ones of the last week not hidden. A read
    filter, so hiding by age writes nothing (no event, no email)."""
    return {"$or": [{"done": False},
                    {"done": True, "hidden_at": None,
                     "done_at": {"$gte": now - timedelta(days=SHOWN_DONE_DAYS)}}]}


def list_items(list_name: Optional[str] = None, *, done: Optional[bool] = None,
               due_after: Optional[datetime] = None, due_before: Optional[datetime] = None,
               text: str = "", order: str = "created", limit: int = 200,
               after: Optional[Tuple[datetime, str]] = None, paged: bool = False,
               visible: bool = False, done_after: Optional[datetime] = None,
               done_before: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Oldest first, the order a list is read in; ``order="newest"`` or ``"due"`` (soonest
    first) instead; every filter optional. ``after`` is the last row of the page before,
    as ``(created_at, id)``, for the created orders: the next page starts past it. A paged
    read (``paged``, or any with ``after``) breaks ties on the id, so rows added in one
    millisecond are neither repeated nor skipped across pages."""
    coll = _base.coll(_base.ITEMS)
    if coll is None:
        return []
    query: Dict[str, Any] = {}
    if list_name:
        query["list"] = list_name
    if done is not None:
        query["done"] = bool(done)
    rng = _base.range_filter(due_after, due_before)
    if rng:
        query["due"] = rng
    done_rng = _base.range_filter(done_after, done_before)
    if done_rng:
        query["done_at"] = done_rng
    if text:
        query.update(_base.text_filter(text))
    if visible:
        query = {"$and": [query, _visible(_base.now())]}
    key, way = {"newest": ("created_at", -1), "due": ("due", 1)}.get(order, ("created_at", 1))
    if after is not None and key == "created_at":
        at, last_id = after
        past = "$gt" if way == 1 else "$lt"
        query = {"$and": [query, {"$or": [{"created_at": {past: at}},
                                          {"created_at": at, "_id": {past: last_id}}]}]}
    order_by = [(key, way), ("_id", way)] if (paged or after is not None) else [(key, way)]
    cursor = coll.find(query).sort(order_by).limit(_base.clamp(limit))
    return [_base.out(d) for d in cursor]


# What a name is matched against, at most: far past any real list, a bound on a lifetime
# of done items.
MATCH_POOL = 5000


def match_pool(list_name: Optional[str] = None, *, done: Optional[bool] = None) -> List[Dict[str, Any]]:
    """The rows a name is matched against: the whole list (not one capped page, which
    left the newest of a long list unfindable), oldest first, up to MATCH_POOL."""
    coll = _base.coll(_base.ITEMS)
    if coll is None:
        return []
    query: Dict[str, Any] = {}
    if list_name:
        query["list"] = list_name
    if done is not None:
        query["done"] = bool(done)
    # Insertion order, as a list is read: «the first one» must mean what she listed first.
    cursor = coll.find(query).sort("created_at", 1).limit(MATCH_POOL)
    return [_base.out(d) for d in cursor]


def list_names() -> List[str]:
    """Every list this user has rows in, by name."""
    coll = _base.coll(_base.ITEMS)
    if coll is None:
        return []
    return sorted(str(n) for n in coll.distinct("list") if n)

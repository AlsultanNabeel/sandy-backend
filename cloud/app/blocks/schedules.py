"""SCHEDULES block (sandy_schedules): anything that fires at a time.

{user_id, kind, text, fire_at, recurrence (RRULE or ""), series_start, payload, status}

A repeating row keeps where its series began (`series_start`: the wall time on the user's
clock, no zone), so a rule with a count or an end is counted from there and not from each
ring's own time, and «every day at 8» is eight on whatever clock the user is on now.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from app.blocks import _base, events
from app.blocks.kinds import SCHEDULE, validate
from app.utils.time import USER_TZ

logger = logging.getLogger(__name__)

# "paused": a task stopped by its user, never due until resumed (`blocks/tasks.py`).
STATUSES = ("pending", "sent", "failed", "cancelled", "paused")


def init_schedules_store(mongo_db) -> None:
    if mongo_db is None:
        return
    # The runner's due scan crosses every tenant, so it has its own index, led by status.
    for keys in ([("status", 1), ("fire_at", 1)],
                 [("user_id", 1), ("status", 1), ("fire_at", 1)],
                 [("user_id", 1), ("kind", 1), ("fire_at", 1)]):
        try:
            mongo_db[_base.SCHEDULES].create_index(keys, background=True)
        except Exception as exc:  # noqa: BLE001 — one failed index must not skip the rest
            logger.warning("[blocks] schedules index %s skipped: %s", keys, exc)


def series_start(fire_at: datetime) -> str:
    """The wall time on the user's clock a series starts at, kept without a zone."""
    at = fire_at if fire_at.tzinfo else fire_at.replace(tzinfo=timezone.utc)
    return at.astimezone(USER_TZ).replace(tzinfo=None).isoformat(timespec="seconds")


def month_end_rule(rule: str, at: datetime) -> str:
    """A monthly ``rule`` of the 29th, 30th or 31st rings on a shorter month's last day too: the
    rule says so itself, for the phone and the runner read it alike. Any other rule as it is."""
    parts = dict(p.partition("=")[::2] for p in rule.removeprefix("RRULE:").split(";") if p)
    if parts.get("FREQ") != "MONTHLY" or {"BYDAY", "BYSETPOS", "BYWEEKNO", "BYYEARDAY"} & set(parts):
        return rule
    said = parts.pop("BYMONTHDAY", "")
    day = int(said) if said.isdigit() else at.astimezone(USER_TZ).day if not said else 0
    if day < 29:
        return rule
    return (";".join(f"{k}={v}" for k, v in parts.items())
            + f";BYMONTHDAY={','.join(str(d) for d in range(28, day + 1))};BYSETPOS=-1")


_MONTH_END = re.compile(r";BYMONTHDAY=28(?:,\d\d)+;BYSETPOS=-1")


def series_anchor(doc: Mapping[str, Any]) -> datetime:
    """Where a repeating row's series begins, on the user's current clock; a row saved
    before the start was kept is anchored at its own time."""
    start = doc.get("series_start")
    if start:
        return datetime.fromisoformat(start).replace(tzinfo=USER_TZ)
    at = doc["fire_at"]
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(USER_TZ)


def _check_status(status: str) -> str:
    if status not in STATUSES:
        raise ValueError(f"status must be one of {STATUSES}, got {status!r}")
    return status


def add(kind: str, text: str, fire_at: datetime, payload: Optional[Mapping[str, Any]] = None, *,
        recurrence: str = "", status: str = "pending",
        created_at: Optional[datetime] = None,
        doc_id: Optional[str] = None) -> str:
    """New schedule id, or "" with no tenant. Bad kind/payload raises KindError."""
    clean = validate(SCHEDULE, kind, payload)
    _check_status(status)
    if not isinstance(fire_at, datetime):
        raise ValueError("fire_at must be a datetime")
    coll = _base.coll(_base.SCHEDULES)
    if coll is None:
        return ""
    at = fire_at if fire_at.tzinfo else fire_at.replace(tzinfo=timezone.utc)
    doc = {
        "_id": doc_id or _base.new_id(),
        "kind": kind,
        "text": str(text or "").strip(),
        "fire_at": fire_at,
        "recurrence": month_end_rule(str(recurrence or "").strip(), at),
        "payload": clean,
        "status": status,
        "created_at": created_at or _base.now(),
        # Where it came in (chat, voice, robot, app, system): the app's «where it came from».
        "source": events.current_source(),
    }
    if doc["recurrence"]:
        doc["series_start"] = series_start(fire_at)
    _base.write("created", _base.SCHEDULES, doc["_id"], coll,
                lambda s: coll.insert_one(doc, session=s), created=doc, text=doc["text"])
    _told(kind, "reminder_added")
    return doc["_id"]


def get(schedule_id: str) -> Optional[Dict[str, Any]]:
    coll = _base.coll(_base.SCHEDULES)
    if coll is None or not schedule_id:
        return None
    return _base.out(coll.find_one({"_id": schedule_id}))


def _given(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """A payload read from a row without the runner's own count of its push tries, which no kind
    names: written back with it, the change was refused."""
    return {k: v for k, v in payload.items() if k != "tries"}


def update(schedule_id: str, *, text: Optional[str] = None,
           fire_at: Optional[datetime] = None, recurrence: Optional[str] = None,
           payload: Optional[Mapping[str, Any]] = None, status: Optional[str] = None,
           keep_series: bool = False) -> bool:
    """Change fields; True when the schedule exists. A new time or repeat starts the
    series again from the row's time, unless ``keep_series`` (a skipped occurrence)."""
    coll = _base.coll(_base.SCHEDULES)
    if coll is None or not schedule_id:
        return False
    current = coll.find_one({"_id": schedule_id}, {"kind": 1, "fire_at": 1, "recurrence": 1})
    if current is None:
        return False
    changes: Dict[str, Any] = {}
    unset: Dict[str, str] = {}
    if text is not None:
        changes["text"] = str(text).strip()
    if fire_at is not None:
        changes["fire_at"] = fire_at
    if recurrence is not None:
        changes["recurrence"] = str(recurrence).strip()
    if payload is not None:
        changes["payload"] = validate(SCHEDULE, current["kind"], _given(payload))
    if status is not None:
        changes["status"] = _check_status(status)
    if fire_at is not None or recurrence is not None:
        # no phone holds the new time until it says so (`arm`)
        changes["armed"], changes["armed_once"] = [], []
    if fire_at is not None:
        # A new time is a new ring: a runner still firing the old one settles nothing over it
        # (`schedule_runner._settle`), and its push tries start again, or the robot stays silent.
        unset.update(claimed_until="", fire_tries="")
        if payload is None:
            unset["payload.tries"] = ""
    if (fire_at is not None or recurrence is not None) and not keep_series:
        rule = _MONTH_END.sub("", changes.get("recurrence", current.get("recurrence")) or "")
        at = changes.get("fire_at", current["fire_at"])
        at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        if rule:   # counted from the day it is on now
            changes["recurrence"] = month_end_rule(rule, at)
        if changes.get("recurrence", current.get("recurrence")):
            changes["series_start"] = series_start(changes.get("fire_at", current["fire_at"]))
        else:
            unset["series_start"] = ""
    if changes or unset:
        _base.write("updated", _base.SCHEDULES, schedule_id, coll,
                    lambda s: coll.update_one({"_id": schedule_id},
                                              {**({"$set": changes} if changes else {}),
                                               **({"$unset": unset} if unset else {})}, session=s))
        _told(current["kind"], "reminder_done" if status == "cancelled" else "")
    return True


def snooze(row: Mapping[str, Any], at: datetime, copy_id: Optional[str] = None) -> Optional[str]:
    """Ring a reminder that rang once more, at ``at``; the id that will ring.
    A one-off goes back to pending at the new time; a repeat gets a one-time copy (its
    payload kept, so an alarm stays an alarm; ``copy_id`` when the phone named it) and its
    series is left as it is. Shared by `POST /api/schedules/<id>/snooze` (the notification's
    «later») and `schedule_update`."""
    if row.get("recurrence"):
        return add(row.get("kind") or "reminder", row.get("text", ""), at,
                   _given(row.get("payload") or {}) or None, doc_id=copy_id) or None
    return row["id"] if update(row["id"], fire_at=at, status="pending") else None


def arm(token: str, ids: List[str], once: Optional[List[str]] = None) -> int:
    """The phone with push ``token`` has these reminders scheduled itself, and no others of
    this user: it is kept on each (`armed`) and the runner pushes it none of them. A repeat
    in ``once`` is held there for its next ring only (its first time is past what the phone's
    own repeat can start at): it is kept in `armed_once` too, and once that ring is settled
    the runner pushes the ones after it. Rows matched."""
    coll = _base.coll(_base.SCHEDULES)
    if coll is None or not token:
        return 0
    once = [i for i in (once or []) if i in ids]
    whole = [i for i in ids if i not in once]
    held = coll.update_many({"_id": {"$in": list(ids)}, "kind": "reminder"},
                            {"$addToSet": {"armed": token}}).matched_count
    coll.update_many({"_id": {"$in": once}, "kind": "reminder"}, {"$addToSet": {"armed_once": token}})
    coll.update_many({"_id": {"$in": whole}, "armed_once": token}, {"$pull": {"armed_once": token}})
    coll.update_many({"_id": {"$nin": list(ids)}, "$or": [{"armed": token}, {"armed_once": token}]},
                     {"$pull": {"armed": token, "armed_once": token}})
    return held


def delete(schedule_id: str) -> bool:
    coll = _base.coll(_base.SCHEDULES)
    if coll is None or not schedule_id:
        return False
    row = coll.find_one({"_id": schedule_id}, {"kind": 1})
    if row is None:
        return False
    gone = _base.write("deleted", _base.SCHEDULES, schedule_id, coll,
                       lambda s: coll.delete_one({"_id": schedule_id}, session=s).deleted_count > 0)
    if gone:
        _told(row["kind"])
    return gone


def _told(kind: str, scene: str = "") -> None:
    """Every write here, once it is kept, reaches the user's phones (`services/schedule_sync`) and
    a reminder's his robot's wall, with ``scene`` for what became of it (`features/new_look`)."""
    from app.features import new_look
    from app.services import schedule_sync

    schedule_sync.changed(kind)
    if kind == "reminder":
        new_look.show(scene, wall_too=True)


def list_schedules(kind: Optional[str] = None, *, status: Optional[str] = None,
                   since: Optional[datetime] = None, until: Optional[datetime] = None,
                   text: str = "", fired_since: Optional[datetime] = None,
                   limit: int = 200) -> List[Dict[str, Any]]:
    """Soonest first; ``since``/``until`` bound ``fire_at``, ``fired_since`` the last ring;
    every filter optional."""
    coll = _base.coll(_base.SCHEDULES)
    if coll is None:
        return []
    query: Dict[str, Any] = {}
    if kind:
        query["kind"] = kind
    if status:
        query["status"] = status
    rng = _base.range_filter(since, until)
    if rng:
        query["fire_at"] = rng
    if text:
        query.update(_base.text_filter(text))
    if fired_since is not None:
        query["fired_at"] = {"$gte": fired_since}
    cursor = coll.find(query).sort("fire_at", 1).limit(_base.clamp(limit))
    return [_base.out(d) for d in cursor]

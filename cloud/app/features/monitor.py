"""What is wrong with the server, and the one report of it (24 Dec 2026): `sandy_monitor`.

Built on what already reports (ARCHITECTURE_MAP §2.14), never beside it: the breakers' states,
the schedule runner's ticks, the robots' `last_seen`, and two counts kept here because nothing
kept them (`note`: a voice call that could not open its model, a browser Steel would not give).

`WATCHED` are the few that alert: her chat model, voice, the browser, the background jobs, the
nightly backup, and a robot. Everything else goes into `report` and never alerts. The database
is not among them: a server that cannot reach it cannot read whom to tell either, so `/health`
answers 503 and the outside check (`scripts/uptime_check.py`) emails the owner.

Nothing here keeps or says a person's words: a row is a word for what is wrong, the accounts
it goes to and its times; the report is states and counts.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.db import get_db

logger = logging.getLogger(__name__)

COLL = "sandy_monitor"
WATCHED = ("model", "voice", "browser", "jobs", "backup", "robot")
# This many tries in a row that failed is an outage, not one bad call.
FAILS_IN_ROW = 3
# The nightly backup runs every 24 hours: past this, the last one failed or never ran.
BACKUP_STALE = timedelta(hours=26)
# A robot that is not heard for this long is gone, not a Wi-Fi blip.
ROBOT_GONE = timedelta(minutes=10)
# A robot gone longer than this before the monitor first saw it is not news.
ROBOT_RECENT = timedelta(hours=24)
# The chat model's own breaker: when it is open she answers from the fallback or not at all.
MODEL_BREAKER = "openai"

_lock = threading.Lock()
_in_row: Dict[str, int] = {}


def init(mongo_db) -> None:
    try:
        mongo_db[COLL].create_index([("kind", 1), ("open", 1)], background=True)
    except PyMongoError as e:  # an index must not stop the boot
        logger.warning("[monitor] index: %s", e)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _utc(at: Any) -> Optional[datetime]:
    if not isinstance(at, datetime):
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def note(what: str, ok: bool) -> None:
    """One try of `voice` or `browser`: a success starts the count again."""
    with _lock:
        _in_row[what] = 0 if ok else _in_row.get(what, 0) + 1


def fails_in_row(what: str) -> int:
    with _lock:
        return _in_row.get(what, 0)


def _backup_at(db) -> Optional[datetime]:
    row = db[COLL].find_one({"_id": "backup"}) if db is not None else None
    return _utc((row or {}).get("at"))


def failing(db=None, now: Optional[datetime] = None) -> Dict[str, bool]:
    """Each watched check but the robots: True when it is failing now."""
    from app.services import schedule_runner
    from app.utils import circuit_breaker

    db = db if db is not None else get_db()
    now = now or _now()
    ticks = schedule_runner.health()
    backup = _backup_at(db)
    return {
        "model": circuit_breaker.states().get(MODEL_BREAKER) == "OPEN",
        "voice": fails_in_row("voice") >= FAILS_IN_ROW,
        "browser": fails_in_row("browser") >= FAILS_IN_ROW,
        # Empty where another worker runs the jobs: that one says.
        "jobs": bool(ticks) and not ticks.get("ok", True),
        # Never marked yet is not a failure: the first night has not come.
        "backup": backup is not None and now - backup > BACKUP_STALE,
    }


def robots_gone(db=None, now: Optional[datetime] = None) -> List[Dict[str, str]]:
    """Paired robots not heard for `ROBOT_GONE`, heard within `ROBOT_RECENT`: ``{node_id, user_id}``."""
    db = db if db is not None else get_db()
    if db is None:
        return []
    now = now or _now()
    rows = db["sandy_nodes"].find(
        {"last_seen": {"$gte": now - ROBOT_RECENT, "$lt": now - ROBOT_GONE},
         "user_id": {"$nin": [None, ""]}},
        {"node_id": 1, "user_id": 1})
    return [{"node_id": str(r["node_id"]), "user_id": str(r["user_id"])} for r in rows
            if r.get("node_id")]


def report(db=None, now: Optional[datetime] = None) -> Dict[str, Any]:
    """The one report, for the owner's page: states and counts, no account and no words."""
    from app.services import apns
    from app.utils import circuit_breaker
    from app.integrations import error_tracking

    db = db if db is not None else get_db()
    now = now or _now()
    database = False
    if db is not None:
        try:
            db.command("ping")
            database = True
        except PyMongoError:
            database = False
    backup = _backup_at(db) if database else None
    since = now - timedelta(hours=24)
    crashes = db["sandy_robot_events"].count_documents(
        {"at": {"$gte": since}, "kind": "crash"}) if database else 0
    return {
        "at": now.isoformat(),
        "failing": failing(db, now) if database else {},
        "robots_gone": len(robots_gone(db, now)) if database else 0,
        "database": database,
        "backup_at": backup.isoformat() if backup else None,
        "in_row": {w: fails_in_row(w) for w in ("voice", "browser")},
        # The rest: said here, never alerted.
        "breakers": circuit_breaker.states(),
        "robot_crashes_24h": crashes,
        "push_ready": apns.is_configured(),
        "sentry": error_tracking.is_enabled(),
    }

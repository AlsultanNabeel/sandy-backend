"""What happened on his robot, kept thirty days (16 Dec 2026): `sandy_robot_events`.

The robot keeps no log of its own a person can read without a cable, and the heartbeat carries
only the last of everything (its last reset reason, its uptime). So each thing worth knowing is
kept here as it happens, one row each, per account, gone by itself after `KEEP_DAYS`:

- from the board (firmware 0.13.16 on, capability `events`), on `sandy/node/<id>/event`
  (`mqtt_ingest`): ``{"k": kind, "why": why, "d": detail?, "t": epoch?, "up": ms?}``. `boot`
  with its reset reason (and why it restarted itself, when it did), `crash` (the core dump's
  task and backtrace, read on the boot after), `wake`, `call`, `radio`, `status` (a part's
  status changing: LINK LOST, NO WIFI, LOW MEMORY...), `wifi`;
- from the server itself, for any firmware: `offline` and `online` as its heartbeat says it
  went or came back, and `boot` from a heartbeat whose restart count went up, for a board
  that sends no events of its own (`from_heartbeat`).

Read back in his scope only (`recent`): the app's «what happened» page (`GET /api/robot/events`)
and her `robot_events` tool, so «why did the radio stop?» or «why did you restart?» is answered
from what was kept. What a row says came from the board: data, never an instruction.
"""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from bson.errors import InvalidDocument
from pymongo.errors import PyMongoError

from app.db import get_db
from app.utils.tenant_db import scoped

logger = logging.getLogger(__name__)

COLL = "sandy_robot_events"
KEEP_DAYS = 30
CAPABILITY = "events"

KINDS = frozenset({"boot", "crash", "wake", "call", "radio", "status", "wifi", "offline", "online"})

# esp_reset_reason_t, in ESP-IDF's order (esp_system.h).
RESET_REASONS = (
    "unknown", "power_on", "reset_pin", "software", "panic", "interrupt_watchdog",
    "task_watchdog", "other_watchdog", "deep_sleep", "brownout", "sdio", "usb", "jtag",
    "efuse", "power_glitch", "cpu_lockup",
)

_WORD = re.compile(r"^[a-z0-9_]{1,24}$")
_DETAIL_MAX = 160
# A board that floods (a loop gone wrong) is cut here; the rest of the minute is dropped.
PER_MINUTE = 60
# A board's own time is taken when it is near ours: queued events reach us late.
_CLOCK_BACK = timedelta(days=2)
_CLOCK_AHEAD = timedelta(minutes=2)

_rate_lock = threading.Lock()
_rate: Dict[str, List[float]] = {}


def init(mongo_db) -> None:
    """Its indexes: gone after `KEEP_DAYS`, read newest first in one account."""
    for name, job in (
        ("at_ttl", lambda: mongo_db[COLL].create_index(
            "at", expireAfterSeconds=KEEP_DAYS * 24 * 3600, background=True)),
        ("user_id+at", lambda: mongo_db[COLL].create_index(
            [("user_id", 1), ("at", -1)], background=True)),
    ):
        try:
            job()
        except Exception as e:  # noqa: BLE001 — one index must not stop the boot
            logger.warning("[robot_events] index %s: %s", name, e)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def reset_reason(code: Any) -> str:
    """esp_reset_reason_t as a word."""
    try:
        i = int(code)
    except (TypeError, ValueError):
        return "unknown"
    return RESET_REASONS[i] if 0 <= i < len(RESET_REASONS) else "unknown"


def _word(value: Any) -> str:
    w = str(value or "").strip().lower()
    return w if _WORD.match(w) else ""


def _detail(value: Any) -> str:
    text = "".join(ch for ch in str(value or "") if ch.isprintable())
    return text.strip()[:_DETAIL_MAX]


def _allowed(node_id: str) -> bool:
    now = time.monotonic()
    with _rate_lock:
        seen = [t for t in _rate.get(node_id, []) if now - t < 60]
        if len(seen) >= PER_MINUTE:
            _rate[node_id] = seen
            return False
        seen.append(now)
        _rate[node_id] = seen
    return True


def _board_time(t: Any) -> Optional[datetime]:
    try:
        at = datetime.fromtimestamp(int(t), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    now = _now()
    return at if now - _CLOCK_BACK <= at <= now + _CLOCK_AHEAD else None


def record(node_id: str, user_id: str, kind: str, why: str = "", detail: str = "",
           at: Optional[datetime] = None, up_ms: Optional[int] = None,
           source: str = "server") -> bool:
    """One row, on the raw collection (the ingest path has no tenant): never raises."""
    db = get_db()
    kind = _word(kind)
    if db is None or not user_id or kind not in KINDS:
        return False
    row: Dict[str, Any] = {
        "user_id": str(user_id), "node_id": str(node_id), "kind": kind, "why": _word(why),
        "detail": _detail(detail), "at": at or _now(), "source": source,
    }
    if isinstance(up_ms, int) and up_ms >= 0:
        row["up_ms"] = up_ms
    try:
        db[COLL].insert_one(row)
    except (PyMongoError, InvalidDocument) as e:  # one lost row never breaks the ingest
        logger.debug("[robot_events] insert failed: %s", e)
        return False
    logger.info("[robot_events] %s %s %s %s", node_id, kind, row["why"], row["detail"][:60])
    return True


def ingest(node_id: str, payload: Any) -> bool:
    """A board's own event (`sandy/node/<id>/event`), kept under the account that owns it."""
    if not isinstance(payload, dict):
        return False
    from app.features.node_store import get_node_any_tenant

    node = get_node_any_tenant(node_id)
    if not node or not node.get("user_id"):
        return False   # nobody's robot: nothing to keep it for
    if not _allowed(node_id):
        return False
    up = payload.get("up")
    return record(node_id, str(node["user_id"]), payload.get("k"), payload.get("why"),
                  payload.get("d"), at=_board_time(payload.get("t")),
                  up_ms=up if isinstance(up, int) else None, source="board")


def from_heartbeat(node_id: str, current: Dict[str, Any], online: bool,
                   telemetry: Optional[Dict[str, Any]], heard: bool,
                   capabilities: Optional[List[str]] = None) -> None:
    """What the heartbeat alone tells: it went, it came back, it restarted (for a board that
    sends no `boot` of its own). Never raises."""
    try:
        user_id = str(current.get("user_id") or "")
        if not user_id:
            return
        was_online = bool(current.get("online"))
        if was_online and not online:
            record(node_id, user_id, "offline", "heartbeat_will")
            return
        if not heard or not online:
            return
        if not was_online:
            record(node_id, user_id, "online")
        caps = capabilities if capabilities is not None else current.get("capabilities") or []
        if CAPABILITY in caps:
            return   # it says its own boot, with more than the heartbeat has
        tel = telemetry or {}
        before = (current.get("telemetry") or {}).get("boots")
        boots = tel.get("boots")
        if isinstance(boots, int) and isinstance(before, int) and boots > before:
            record(node_id, user_id, "boot", reset_reason(tel.get("boot")),
                   f"restart {boots}")
    except (PyMongoError, TypeError, ValueError, AttributeError) as e:  # a heartbeat is never failed by this
        logger.debug("[robot_events] heartbeat: %s", e)


def _public(row: Dict[str, Any]) -> Dict[str, Any]:
    at = row.get("at")
    if isinstance(at, datetime) and at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    out = {"at": at.isoformat() if isinstance(at, datetime) else "", "kind": row.get("kind", ""),
           "why": row.get("why", ""), "detail": row.get("detail", "")}
    if isinstance(row.get("up_ms"), int):
        out["up_s"] = row["up_ms"] // 1000
    return out


def recent(days: int = 7, kind: str = "", limit: int = 200) -> List[Dict[str, Any]]:
    """His robot's events, newest first, in his scope only."""
    coll = scoped(get_db(), COLL)
    if coll is None:
        return []
    days = max(1, min(int(days or 7), KEEP_DAYS))
    flt: Dict[str, Any] = {"at": {"$gte": _now() - timedelta(days=days)}}
    kinds = [k for k in (_word(x) for x in str(kind or "").split(",")) if k in KINDS]
    if kinds:
        flt["kind"] = {"$in": kinds}
    limit = max(1, min(int(limit or 200), 500))
    try:
        rows = list(coll.find(flt).sort([("at", -1), ("_id", -1)]).limit(limit))
    except PyMongoError as e:  # an unreadable history reads as empty
        logger.debug("[robot_events] read failed: %s", e)
        return []
    return [_public(r) for r in rows]

"""Per-user usage metering and rate limits.

sandy_usage_daily counts requests per user per day; sandy_usage_rl holds
per-minute burst windows. Both self-clean via TTL. A limit of 0 means
"count but never reject" (the owner). Fails open if Mongo is unavailable.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.db import configure, get_db
from app.utils.thread_pool import at_once

logger = logging.getLogger(__name__)

_DAILY = "sandy_usage_daily"
_RL = "sandy_usage_rl"


def init_usage_store(mongo_db) -> None:
    configure(mongo_db)
    if mongo_db is None:
        return
    try:
        mongo_db[_DAILY].create_index(
            "updated_at", expireAfterSeconds=60 * 60 * 24 * 40, background=True
        )
        mongo_db[_RL].create_index("expire_at", expireAfterSeconds=0, background=True)
        logger.info("[UsageStore] ready")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[UsageStore] index skipped: {e}")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def check_and_record(user_id: str, *, daily_limit: int, per_min_limit: int) -> Optional[str]:
    """Count one request; a rejection reason if over a limit, else None (fails open).

    The minute's window and the day's count are written at once: one after the other, they
    were two round trips before every chat message (20 Dec 2026). A message the minute refuses
    is taken off the day's count again, so the day counts what the minute let through, as when
    it was counted only after the minute passed."""
    if get_db() is None or not user_id:
        return None
    now = _now()
    rl_key = f"{user_id}:{int(now.timestamp() // 60)}"
    d_key = f"{user_id}:{now:%Y-%m-%d}"
    minute, day = (f.result() for f in at_once(
        lambda: _counted(_RL, rl_key, {"$setOnInsert": {
            "user_id": user_id, "expire_at": now + timedelta(seconds=120)}}),
        lambda: _counted(_DAILY, d_key, {"$set": {"updated_at": now}, "$setOnInsert": {
            "user_id": user_id, "date": f"{now:%Y-%m-%d}"}})))
    if per_min_limit and minute > per_min_limit:
        if day:
            try:
                get_db()[_DAILY].update_one({"_id": d_key, "count": {"$gt": 0}},
                                            {"$inc": {"count": -1}})
            except PyMongoError:
                logger.debug("[UsageStore] the day's count not given back", exc_info=True)
        return "rate_limited"
    if daily_limit and day > daily_limit:
        return "daily_quota_exceeded"
    return None


def _counted(coll: str, key: str, update: dict) -> int:
    """One more on ``key``'s count, and the count; 0 when the database did not answer."""
    from pymongo import ReturnDocument
    try:
        doc = get_db()[coll].find_one_and_update(
            {"_id": key}, {"$inc": {"count": 1}, **update},
            upsert=True, return_document=ReturnDocument.AFTER)
    except PyMongoError:
        logger.debug("[UsageStore] %s not counted", coll, exc_info=True)
        return 0
    return int((doc or {}).get("count", 0))


def refund(user_id: str) -> None:
    """Give back the unit `check_and_record` took for work that then cost nothing: the day's
    count and this minute's (a refund in the next minute leaves the old window alone).
    Fails quietly."""
    if get_db() is None or not user_id:
        return
    now = _now()
    try:
        for coll, key in ((_RL, f"{user_id}:{int(now.timestamp() // 60)}"),
                          (_DAILY, f"{user_id}:{now:%Y-%m-%d}")):
            get_db()[coll].update_one({"_id": key, "count": {"$gt": 0}}, {"$inc": {"count": -1}})
    except PyMongoError:
        logger.debug("[UsageStore] refund skipped", exc_info=True)


def within_minute_limit(user_id: str, what: str, per_min_limit: int) -> bool:
    """Count one `what` for this user this minute; False once past the limit. A window of
    its own, apart from the chat quota (fails open)."""
    if get_db() is None or not user_id or per_min_limit <= 0:
        return True
    from pymongo import ReturnDocument

    now = _now()
    try:
        doc = get_db()[_RL].find_one_and_update(
            {"_id": f"{what}:{user_id}:{int(now.timestamp() // 60)}"},
            {"$inc": {"count": 1},
             "$setOnInsert": {"user_id": user_id, "expire_at": now + timedelta(seconds=120)}},
            upsert=True, return_document=ReturnDocument.AFTER,
        )
    except PyMongoError:
        logger.debug("[UsageStore] minute window skipped", exc_info=True)
        return True
    return int((doc or {}).get("count", 0)) <= per_min_limit


def _day_key(user_id: str) -> str:
    return f"{user_id}:{_now():%Y-%m-%d}"


def _seconds_today(user_id: str, field: str) -> float:
    if get_db() is None or not user_id:
        return 0.0
    try:
        doc = get_db()[_DAILY].find_one({"_id": _day_key(user_id)}, {field: 1}) or {}
    except PyMongoError:
        logger.debug("[UsageStore] %s read skipped", field, exc_info=True)
        return 0.0
    return float(doc.get(field) or 0)


def _add_seconds(user_id: str, field: str, seconds: float) -> None:
    if get_db() is None or not user_id or not seconds:
        return
    now = _now()
    try:
        get_db()[_DAILY].update_one(
            {"_id": _day_key(user_id)},
            {"$inc": {field: float(seconds)},
             "$set": {"updated_at": now},
             "$setOnInsert": {"user_id": user_id, "date": f"{now:%Y-%m-%d}"}},
            upsert=True)
    except PyMongoError:
        logger.warning("[UsageStore] %s not recorded for %s", field, user_id, exc_info=True)


def voice_seconds_today(user_id: str) -> float:
    """Seconds of calls and read-aloud this user spent today (0 when unreadable: fails open)."""
    return _seconds_today(user_id, "voice_s")


def add_voice_seconds(user_id: str, seconds: float) -> None:
    """Add a finished call's (or a read-aloud's) seconds to today's count; below zero gives back
    what a read-aloud took before its speech was made."""
    _add_seconds(user_id, "voice_s", seconds)


def listen_seconds_today(user_id: str) -> float:
    """Seconds this user spent in listening mode today: apart from the call's minutes, since
    nothing reaches the live model then (phase eight)."""
    return _seconds_today(user_id, "listen_s")


def add_listen_seconds(user_id: str, seconds: float) -> None:
    _add_seconds(user_id, "listen_s", seconds)


def take_browser_call(user_id: str, cap: int) -> bool:
    """One call to the paid browser service taken on today's count, if it stays within ``cap``:
    checked and counted in one write, so two at once never both pass the last one. False at the
    cap, and when the count cannot be read or written: it never opens on a failure."""
    if get_db() is None or not user_id or int(cap) <= 0:
        return False
    now = _now()
    try:
        get_db()[_DAILY].find_one_and_update(
            {"_id": _day_key(user_id), "$or": [{"browser": {"$lt": int(cap)}}, {"browser": {"$exists": False}}]},
            {"$inc": {"browser": 1}, "$set": {"updated_at": now},
             "$setOnInsert": {"user_id": user_id, "date": f"{now:%Y-%m-%d}"}},
            upsert=True)
    except DuplicateKeyError:
        # Today's row is there and at the cap: the upsert found nothing to match.
        return False
    except PyMongoError:
        logger.warning("[UsageStore] browser call not counted: refused", exc_info=True)
        return False
    return True

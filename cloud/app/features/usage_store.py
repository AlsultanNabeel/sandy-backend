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
    """Count one request; a rejection reason if over a limit, else None (fails open)."""
    if get_db() is None or not user_id:
        return None
    from pymongo import ReturnDocument

    now = _now()
    # Per-minute burst window.
    try:
        rl_key = f"{user_id}:{int(now.timestamp() // 60)}"
        rl = get_db()[_RL].find_one_and_update(
            {"_id": rl_key},
            {"$inc": {"count": 1},
             "$setOnInsert": {"user_id": user_id, "expire_at": now + timedelta(seconds=120)}},
            upsert=True, return_document=ReturnDocument.AFTER,
        )
        if per_min_limit and int((rl or {}).get("count", 0)) > per_min_limit:
            return "rate_limited"
    except Exception:  # noqa: BLE001
        logger.debug("ignoring non-critical error", exc_info=True)
    # Daily quota.
    try:
        d_key = f"{user_id}:{now:%Y-%m-%d}"
        d = get_db()[_DAILY].find_one_and_update(
            {"_id": d_key},
            {"$inc": {"count": 1},
             "$set": {"updated_at": now},
             "$setOnInsert": {"user_id": user_id, "date": f"{now:%Y-%m-%d}"}},
            upsert=True, return_document=ReturnDocument.AFTER,
        )
        if daily_limit and int((d or {}).get("count", 0)) > daily_limit:
            return "daily_quota_exceeded"
    except Exception:  # noqa: BLE001
        logger.debug("ignoring non-critical error", exc_info=True)
    return None


def over_limit(user_id: str, *, daily_limit: int, per_min_limit: int) -> Optional[str]:
    """Whether one more request would be past a limit, counting nothing: for a call that is
    charged only once it worked (`check_and_record` afterwards). Fails open."""
    if get_db() is None or not user_id:
        return None
    now = _now()
    try:
        rl = get_db()[_RL].find_one({"_id": f"{user_id}:{int(now.timestamp() // 60)}"}) or {}
        if per_min_limit and int(rl.get("count", 0)) >= per_min_limit:
            return "rate_limited"
        d = get_db()[_DAILY].find_one({"_id": f"{user_id}:{now:%Y-%m-%d}"}) or {}
        if daily_limit and int(d.get("count", 0)) >= daily_limit:
            return "daily_quota_exceeded"
    except PyMongoError:
        logger.debug("[UsageStore] limit read skipped", exc_info=True)
    return None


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


def voice_seconds_today(user_id: str) -> float:
    """Seconds of calls and read-aloud this user spent today (0 when unreadable: fails open)."""
    if get_db() is None or not user_id:
        return 0.0
    try:
        doc = get_db()[_DAILY].find_one({"_id": _day_key(user_id)}, {"voice_s": 1}) or {}
    except PyMongoError:
        logger.debug("[UsageStore] voice seconds read skipped", exc_info=True)
        return 0.0
    return float(doc.get("voice_s") or 0)


def add_voice_seconds(user_id: str, seconds: float) -> None:
    """Add a finished call's (or a read-aloud's) seconds to today's count."""
    if get_db() is None or not user_id or seconds <= 0:
        return
    now = _now()
    try:
        get_db()[_DAILY].update_one(
            {"_id": _day_key(user_id)},
            {"$inc": {"voice_s": float(seconds)},
             "$set": {"updated_at": now},
             "$setOnInsert": {"user_id": user_id, "date": f"{now:%Y-%m-%d}"}},
            upsert=True)
    except PyMongoError:
        logger.warning("[UsageStore] voice seconds not recorded for %s", user_id, exc_info=True)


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

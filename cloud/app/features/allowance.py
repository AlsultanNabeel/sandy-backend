"""What each user costs to run this month, and the most he may.

Every paid call ends up in the turn trace (`trace_store`), whose rows live thirty days; the
month's sum per user is kept here, added to as each trace is written, so the limit is one read.
The month is UTC's, as the day's counts are (`usage_store`).

The limit, in US dollars a month: the user's own (`sandy_users.spend_limit_usd`, set from the
owner's page), else none for the owner's accounts, else `SANDY_MONTHLY_LIMIT_USD`. 0 is no limit.

Past it she is never silent: she goes on with the light model and the tools of `ESSENTIAL`
(`brain/router`, a call: `brain/voice.declarations`), so talk, a hard moment, his reminders and
his devices all still work. What costs more waits for the new month: pictures, search, the
browser, his outside services, read-aloud, tasks and background work. Nothing already running is cut. A read that
fails never limits anyone.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from app import config
from app.db import get_db
from app.errors import SandyError
from app.features import users_store

logger = logging.getLogger(__name__)

COLLECTION = "sandy_usage_monthly"
KEEP_S = 400 * 24 * 3600
# He is told once a month when this share of it is gone.
NEAR = 0.8
MAX_LIMIT_USD = 1000.0
# What the refusals say (`lang` phrases «limit_<code>», «job_<code>», «fill_<code>»).
CODE = "allowance"

OK, NEARLY, OVER, UNLIMITED = "ok", "near", "over", "unlimited"

KINDS = ("chat", "voice", "search", "images", "browser", "background")
_FEE_KINDS = {"exa_search": "search", "flux_image": "images", "flux_edit": "images",
              "openai_image": "images", "steel_tool": "browser", "steel_hour": "browser",
              "driver_hour": "browser"}

# The tools she keeps past the limit: his devices, his reminders, his lists and the stop;
# none of them costs a paid call of its own.
ESSENTIAL = frozenset({
    "device_control", "device_state", "scene_apply", "room_restore", "schedule", "schedule_update",
    "schedule_cancel", "list_add", "list_update", "list_delete", "log_update", "log_delete",
    "recall", "remember", "undo", "stop_everything", "resume_everything", "job_stop",
    "task_list", "task_cancel", "radio_control", "notifications", "weather", "summarize", "self_state",
})
# Model work outside a turn that waits for the new month; each has the code's own words instead.
PAUSED = frozenset({"daily_nudge", "weekly_summary", "photo_tags"})


class AllowanceUsed(SandyError):
    """This month's allowance is used, and the work asked for waits for the next."""

    http_status = 429
    code = CODE


def init_allowance(mongo_db) -> None:
    if mongo_db is None:
        return
    for keys, extra in (([("updated_at", 1)], {"expireAfterSeconds": KEEP_S}),
                        ([("user_id", 1)], {}), ([("month", 1)], {})):
        try:
            mongo_db[COLLECTION].create_index(keys, background=True, **extra)
        except PyMongoError as exc:  # one index never stops the boot
            logger.warning("[allowance] index %s skipped: %s", keys, exc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _month() -> str:
    return f"{_now():%Y-%m}"


def _key(user_id: str) -> str:
    return f"{user_id}:{_month()}"


def renews_on() -> str:
    """The first day of the next month, when it starts again."""
    now = _now()
    year, month = (now.year + 1, 1) if now.month == 12 else (now.year, now.month + 1)
    return f"{year:04d}-{month:02d}-01"


def kind_of(source: str, doing: str = "") -> str:
    """Which of `KINDS` a model call is, by its turn's source and the work it was for."""
    if source in ("chat", "voice"):
        return source
    if doing in ("read_aloud", "robot_voice"):
        return "voice"
    if doing.startswith("browser"):
        return "browser"
    return "background"


def kind_of_fee(name: str) -> str:
    return _FEE_KINDS.get(name, "background")


def add(user_id: str, spent: Dict[str, float]) -> None:
    """``spent`` ({kind: dollars}) on this month's sum. Never raises."""
    spent = {k: v for k, v in spent.items() if v > 0}
    if not user_id or not spent or get_db() is None:
        return
    try:
        get_db()[COLLECTION].update_one(
            {"_id": _key(user_id)},
            {"$inc": {"usd": sum(spent.values()), **{f"by.{k}": v for k, v in spent.items()}},
             "$set": {"updated_at": _now()},
             "$setOnInsert": {"user_id": user_id, "month": _month()}}, upsert=True)
    except PyMongoError:
        logger.warning("[allowance] a cost was not added for %s", user_id, exc_info=True)


def limit_for(user_id: str) -> float:
    """His limit in dollars a month; 0 for none."""
    from app.api.metering import is_owner_account
    own = (users_store.get_user(user_id) or {}).get(users_store.SPEND_LIMIT_FIELD)
    if isinstance(own, (int, float)) and not isinstance(own, bool):
        return max(float(own), 0.0)
    return 0.0 if is_owner_account(user_id) else max(config.SANDY_MONTHLY_LIMIT_USD, 0.0)


def _state(used: float, limit: float) -> str:
    if limit <= 0:
        return UNLIMITED
    return OVER if used >= limit else NEARLY if used >= limit * NEAR else OK


def _row(user_id: str) -> Dict[str, Any]:
    return get_db()[COLLECTION].find_one({"_id": _key(user_id)}) or {}


def month(user_id: str) -> Dict[str, Any]:
    """This month so far: {used_usd, limit_usd (0: none), state, by (kind: dollars)}."""
    limit = limit_for(user_id)
    row = _row(user_id) if get_db() is not None and user_id else {}
    used = float(row.get("usd") or 0)
    return {"used_usd": used, "limit_usd": limit, "state": _state(used, limit),
            "by": {k: float((row.get("by") or {}).get(k) or 0) for k in KINDS}}


def state(user_id: str) -> str:
    """Where he is in this month's allowance; UNLIMITED when it cannot be read."""
    if not user_id or get_db() is None:
        return UNLIMITED
    try:
        return month(user_id)["state"]
    except PyMongoError:
        logger.warning("[allowance] not read for %s: not limited", user_id, exc_info=True)
        return UNLIMITED


def over(user_id: str) -> bool:
    """Whether his allowance is used up; False when it cannot be read."""
    return state(user_id) == OVER


def notice(user_id: str, where: str, now: str = "") -> Optional[Dict[str, str]]:
    """That he is near the end of it, or that he reached it, once a month each in the chat and on
    a call (``where``: chat | voice): {state, text}, or None. In the chat it is the app's line
    under the reply, apart from her words, which may be about anything. ``now``: his `state` when
    the caller has read it."""
    from app.brain import lang
    now = now or state(user_id)
    if now not in (NEARLY, OVER):
        return None
    try:
        told = get_db()[COLLECTION].update_one(
            {"_id": _key(user_id), f"told.{now}_{where}": {"$exists": False}},
            {"$set": {f"told.{now}_{where}": _now()}})
    except PyMongoError:
        logger.warning("[allowance] the notice was not read for %s", user_id, exc_info=True)
        return None
    return {"state": now, "text": lang.say(f"allowance_{now}")} if told.modified_count else None


def for_user(user_id: str) -> Dict[str, Any]:
    """His own page: shares of the allowance, never dollars. ``share`` is None with no limit;
    ``by`` is each kind's part of what he used."""
    m = month(user_id)
    used, limit = m["used_usd"], m["limit_usd"]
    return {"state": m["state"], "renews_on": renews_on(),
            "share": min(round(used / limit, 4), 1.0) if limit > 0 else None,
            "by": [{"kind": k, "share": round(v / used, 4)}
                   for k, v in sorted(m["by"].items(), key=lambda kv: -kv[1]) if v > 0]}


# ── the owner's, across users ────────────────────────────────────────────────

def set_limit(user_id: str, usd: Optional[float]) -> bool:
    """His own limit: dollars a month, 0 for none, None for the default again. False when there
    is no such user. What he was told of the old limit is forgotten."""
    if not users_store.set_spend_limit(user_id, usd):
        return False
    get_db()[COLLECTION].update_one(
        {"_id": _key(user_id)}, {"$unset": {"told": ""}})
    return True


def everyone() -> List[Dict[str, Any]]:
    """Every user with a cost this month, the most first, in dollars, with his limit."""
    out = []
    # بلا سقف: a row a user, for the owner's page.
    for row in get_db()[COLLECTION].find({"month": _month()}):
        uid, used = str(row["user_id"]), float(row.get("usd") or 0)
        user, limit = users_store.get_user(uid) or {}, limit_for(uid)
        out.append({"user_id": uid, "label": str(user.get("name") or user.get("email") or ""),
                    "used_usd": round(used, 6), "limit_usd": limit, "own_limit": users_store.SPEND_LIMIT_FIELD in user,
                    "state": _state(used, limit)})
    return sorted(out, key=lambda u: -u["used_usd"])

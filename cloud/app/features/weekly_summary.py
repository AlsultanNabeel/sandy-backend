"""The weekly summary (phase five, behind the `routines` switch).

One row an account in `sandy_schedules`, kind `weekly_summary`, its `_id` `weekly_summary:<user>`
so there is never a second, repeating weekly (`FREQ=WEEKLY`) from the day and hour he chose
(`set_to`: the Suggestions screen, `PUT /api/suggestions/weekly`). What he chose is read back
from the row's own time on his clock, so it follows him when his clock moves
(`schedule_runner.follow_zone`). Never made by the `schedule` tool or `POST /api/schedules`.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from app.blocks import schedules
from app.utils.time import USER_TZ
from app.utils.user_profiles import current_user_id

KIND = "weekly_summary"
RULE = "FREQ=WEEKLY"
_CLOCK = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


class Refused(ValueError):
    """A day or a time that is none: `code` is bad_day or bad_time (`lang` `weekly_<code>`)."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def _id() -> str:
    return f"{KIND}:{current_user_id() or ''}"


def weekday_of(local: datetime) -> int:
    """1 Sunday … 7 Saturday, as `kinds` and the routines count them."""
    return local.isoweekday() % 7 + 1


def _aware(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def setting() -> Dict[str, Any]:
    """{on, weekday, at}: what he chose, read from the row's time on his clock."""
    row = schedules.get(_id()) if current_user_id() else None
    if not row:
        return {"on": False, "weekday": None, "at": None}
    local = _aware(row["fire_at"]).astimezone(USER_TZ)
    return {"on": True, "weekday": weekday_of(local), "at": local.strftime("%H:%M")}


def _next(weekday: int, at: str, now: datetime) -> datetime:
    """The next ``weekday`` at ``at`` on his clock, after now."""
    hour, minute = (int(x) for x in at.split(":"))
    local = now.astimezone(USER_TZ)
    day = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    day += timedelta(days=(weekday - weekday_of(local)) % 7)
    if day <= local:
        day += timedelta(days=7)
    return day.astimezone(timezone.utc)


def set_to(weekday: Any, at: Any, now: Optional[datetime] = None) -> Dict[str, Any]:
    """His summary on ``weekday`` (1 Sunday … 7 Saturday) at ``at`` ("HH:MM" on his clock): the
    one row made or moved. Refused bad_day / bad_time."""
    if isinstance(weekday, bool) or not isinstance(weekday, int) or not 1 <= weekday <= 7:
        raise Refused("bad_day")
    if not _CLOCK.match(str(at or "")):
        raise Refused("bad_time")
    fire_at = _next(weekday, str(at), now or datetime.now(timezone.utc))
    if schedules.get(_id()):
        schedules.update(_id(), fire_at=fire_at, recurrence=RULE, status="pending")
    else:
        schedules.add(KIND, "", fire_at, recurrence=RULE, doc_id=_id())
    return setting()


def turn_off() -> Dict[str, Any]:
    if schedules.get(_id()):
        schedules.delete(_id())
    return setting()

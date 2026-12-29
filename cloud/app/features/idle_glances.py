"""What her pill says on a glance between tasks (`idle_life`): the time, what is next, the weather,
the date, his birthday; and the days that have a look of their own."""

from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from app.utils.time import as_utc

GLANCE_MOVE = "peek"
GLANCES = ("clock", "next", "weather", "date", "birthday")
# How far ahead «what is next» looks.
NEXT_WITHIN_H = 12
# Occasions: on his birthday, in Ramadan, on the two Eids and on New Year's Day about half her
# beats (`OCCASION_SHARE`) are the occasion's look; in the week before his birthday a glance
# counts down to it. The Islamic dates are the tabular calendar's (`hijri`), which can be a day
# off the sighting where he lives.
PARTY_MOVE, CRESCENT_MOVE = "party", "crescent"
BIRTHDAY_SOON_DAYS = 7


def glance_line(kind: str, user_id: str, local: datetime, state: Optional[Dict[str, Any]] = None) -> str:
    """The line for a glance of ``kind`` in the turn's language, or "" when there is nothing to
    say (no reminder ahead, no weather fetched yet, no birthday this week)."""
    from app.brain import lang
    if kind == "birthday":
        days = birthday_in(state or {}, local.date())
        if days == 1:
            return lang.say("idle_birthday_tomorrow")
        if days and days <= BIRTHDAY_SOON_DAYS:
            return lang.say("idle_birthday_soon", n=lang.number(days))
        return ""
    if kind == "clock":
        return lang.say("idle_clock", time=lang.clock(local.hour, local.minute))
    if kind == "date":
        if lang.current() == lang.AR:
            from app.utils.arabic_days import WEEKDAY_TO_AR_NAME
            weekday, month = WEEKDAY_TO_AR_NAME[local.weekday()], lang.MONTHS[lang.AR][local.month - 1]
        else:
            import calendar
            weekday, month = calendar.day_name[local.weekday()], lang.MONTHS[lang.EN][local.month - 1]
        return lang.say("idle_date", weekday=weekday, day=lang.number(local.day), month=month)
    if kind == "next":
        at, text = next_reminder(local)
        return lang.say("idle_next", time=lang.clock(at.hour, at.minute), text=text) if at else ""
    if kind == "weather":
        from app.features import weather
        from app.utils.thread_pool import submit_background
        city = weather.home_city(user_id)
        if not city:
            return ""
        now = weather.cached(city)
        if not now or str(now.get("temp_c", "")).strip() == "":
            # Fetched off the minute runner; a later glance shows it.
            submit_background(weather.get_weather, city, _label="idle_weather")
            return ""
        return lang.say("idle_weather", temp=lang.number(now["temp_c"]))
    return ""


def next_reminder(local: datetime) -> tuple:
    """(when on his clock, its words) of his next reminder within `NEXT_WITHIN_H`, or (None, "")."""
    from app.blocks import schedules
    now = local.astimezone(timezone.utc)
    rows = schedules.list_schedules("reminder", status="pending", since=now,
                                    until=now + timedelta(hours=NEXT_WITHIN_H), limit=1)
    at = as_utc(rows[0].get("fire_at")) if rows else None
    text = str(rows[0].get("text") or "").strip() if rows else ""
    return (at.astimezone(local.tzinfo), text) if at and text else (None, "")


def glance(state: Dict[str, Any], user_id: str, local: datetime,
            rng: random.Random) -> Optional[Dict[str, Any]]:
    kinds = [k for k in GLANCES if k != state.get("glance")]
    rng.shuffle(kinds)
    for kind in kinds:
        line = glance_line(kind, user_id, local, state)
        if line:
            return {"key": GLANCE_MOVE, "move": GLANCE_MOVE, "line": line, "glance": kind}
    return None


def hijri(day) -> tuple:
    """(year, month, day) on the tabular Islamic calendar for a Gregorian ``date``."""
    jd = day.toordinal() + 1721425
    rest = jd - 1948440 + 10632
    cycle = (rest - 1) // 10631
    rest = rest - 10631 * cycle + 354
    j = ((10985 - rest) // 5316) * ((50 * rest) // 17719) + (rest // 5670) * ((43 * rest) // 15238)
    rest = rest - ((30 - j) // 15) * ((17719 * j) // 50) - (j // 16) * ((15238 * j) // 43) + 29
    month = (24 * rest) // 709
    return 30 * cycle + j - 30, month, rest - (709 * month) // 24


def birthday_in(state: Dict[str, Any], today) -> Optional[int]:
    """Days from ``today`` to his next birthday (0 on the day), or None when unknown."""
    row = state.get("birthday") or {}
    try:
        month, day = int(row["month"]), int(row["day"])
    except (KeyError, TypeError, ValueError):
        return None
    for year in (today.year, today.year + 1):
        # A 29 February birthday is kept on 28 February in a year without one.
        try:
            date = today.replace(year=year, month=month, day=day)
        except ValueError:
            date = today.replace(year=year, month=month, day=day - 1)
        if date >= today:
            return (date - today).days
    return None


def occasion(state: Dict[str, Any], local: datetime) -> Optional[Dict[str, Any]]:
    """Today's occasion on his clock, as a beat, or None."""
    from app.brain import lang
    today = local.date()
    if birthday_in(state, today) == 0:
        return {"key": "birthday", "move": PARTY_MOVE, "line": lang.say("idle_birthday")}
    _, month, day = hijri(today)
    if month == 10 and day <= 3 or month == 12 and 10 <= day <= 13:
        return {"key": "eid", "move": CRESCENT_MOVE, "line": lang.say("idle_eid")}
    if month == 9:
        return {"key": "ramadan", "move": CRESCENT_MOVE, "line": lang.say("idle_ramadan")}
    if today.month == 1 and today.day == 1:
        return {"key": "new_year", "move": PARTY_MOVE, "line": lang.say("idle_new_year")}
    return None

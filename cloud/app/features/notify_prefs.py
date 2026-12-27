"""Which notifications a user wants, and their quiet hours (Profile › Notifications).

Kept on `sandy_users.notifications`: {reminders, daily, proactive, question: bool,
quiet_start, quiet_end: "HH:MM" or ""}. ``question`` is her question of the day, on Today and
in the daily push alike: off, every day has the line about his day instead. The phone applies them to what it rings
itself; the server applies them to its pushes: a kind switched off is not pushed,
and a push inside the quiet hours arrives silently.
"""

from __future__ import annotations

import re
from datetime import datetime, time
from typing import Any, Dict, Optional, Tuple

from app.features import users_store
from app.utils.time import USER_TZ

DEFAULTS: Dict[str, Any] = {"reminders": True, "daily": True, "proactive": True, "question": True,
                            "quiet_start": "", "quiet_end": ""}
SWITCHES = tuple(k for k, v in DEFAULTS.items() if isinstance(v, bool))
# A schedule kind or push → the switch that governs it.
KIND_SWITCH = {"reminder": "reminders", "daily_nudge": "daily", "summary_nudge": "daily"}
_CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def get(user_id: str) -> Dict[str, Any]:
    saved = (users_store.get_user(user_id) or {}).get("notifications") or {}
    return {k: saved.get(k, v) for k, v in DEFAULTS.items()}


def clean(body: Dict[str, Any], user_id: str = "") -> Dict[str, Any]:
    """The known fields of a request, checked; ValueError with what is wrong: `bad_switch` (a switch
    is on or off, nothing else), `time_format`, `quiet_needs_both` (one end set, and the other not
    kept for ``user_id`` either)."""
    out: Dict[str, Any] = {}
    for key in SWITCHES:
        if key in body:
            if not isinstance(body[key], bool):
                raise ValueError("bad_switch")
            out[key] = body[key]
    for key in ("quiet_start", "quiet_end"):
        if key in body:
            value = str(body[key] or "")
            if value and not _CLOCK.match(value):
                raise ValueError("time_format")
            out[key] = value
    ends = [k for k in ("quiet_start", "quiet_end") if k in out]
    if len(ends) == 1 and not out[ends[0]]:
        out.update(quiet_start="", quiet_end="")        # one end taken off takes the window off
    elif ends:
        after = {**(get(user_id) if len(ends) == 1 else {}), **out}
        if bool(after["quiet_start"]) != bool(after["quiet_end"]):
            raise ValueError("quiet_needs_both")
    return out


def save(user_id: str, changes: Dict[str, Any]) -> Dict[str, Any]:
    coll = users_store.collection()
    if coll is not None and user_id and changes:
        coll.update_one({"_id": user_id},
                        {"$set": {f"notifications.{k}": v for k, v in changes.items()}})
    return get(user_id)


def _clock(value: str) -> Optional[time]:
    if not value or not _CLOCK.match(value):
        return None
    h, m = value.split(":")
    return time(int(h), int(m))


def quiet(prefs: Dict[str, Any], at: Optional[datetime] = None) -> bool:
    """Inside the quiet hours (a window may cross midnight, e.g. 23:00–07:00)."""
    start, end = _clock(prefs.get("quiet_start", "")), _clock(prefs.get("quiet_end", ""))
    if start is None or end is None or start == end:
        return False
    now = (at or datetime.now(USER_TZ)).astimezone(USER_TZ).time()
    return start <= now < end if start < end else (now >= start or now < end)


def push_rule(user_id: str, kind: str, at: Optional[datetime] = None) -> Tuple[bool, bool]:
    """(push it?, silently?) for a server push of `kind` to this user now."""
    prefs = get(user_id)
    switch = KIND_SWITCH.get(kind)
    if switch and not prefs.get(switch, True):
        return False, False
    return True, quiet(prefs, at)

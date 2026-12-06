"""The night scan: what he keeps asking for at a steady beat becomes an offer (phase five).

Once a night for each account with the `routines` switch on (at `SCAN_HOUR` on his clock, from
the minute runner, `services/schedule_runner._scan_routines`), the code reads the last month of
what he asked: his additions to a list or to his log (`blocks/events.py`, his own changes only,
not the kinds that are no request, not a row that already repeats, not an add taken back within
ten minutes) and the reads and device commands of his turns that worked
(`trace_store.tools_between`). The same request three times or more, on different days, every
day or on the same weekday, within two hours of the same time, is a routine. Each routine with
a way to be done on its own becomes one suggestion row (`suggestions_store.note`). No model is
called here: the fingerprint is the request's words, normalised, never its meaning.

Nothing here names a field of work: the words in it are his.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.blocks import _base, events, schedules, tasks
from app.brain import lang
from app.brain.matching import match_key
from app.features import suggestions_store, trace_store
from app.utils.ltm_crypto import decrypt_field
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context

logger = logging.getLogger(__name__)

SWITCH = suggestions_store.SWITCH
REPEATS = 3
TIME_SPREAD_MIN = 120
DAILY_DAYS = 7
WEEKLY_DAYS = 35
TAKEN_BACK_MIN = 10
READ_AHEAD_MIN = 15
SCAN_HOUR = 3
SCAN_SECONDS = 5
ACCOUNTS_A_MINUTE = 30
# Log kinds that are no request: what she keeps about him, his moods, summaries, habit ticks.
_NOT_ROUTINE = ("fact", "mood", "summary", "habit")
# Who changed it: him, through any of his ways in; never the system.
_BY_HIM = ("chat", "voice", "robot", "app")
# What says when, not what: left out of a tool's fingerprint.
_TIME_ARGS = ("when", "in_minutes", "due", "since", "until", "period", "first_in_minutes",
              "shift_minutes")
# The tools whose repeat can be done at its time: the reads (a task) and a device command.
_TIMED = (*tasks.READ_TOOLS, "device_control")


class _OutOfTime(Exception):
    """The account's scan ran past `SCAN_SECONDS`: it goes on next night."""


def _check(deadline: float) -> None:
    if time.monotonic() > deadline:
        raise _OutOfTime()


def _key(*parts: Any) -> str:
    return hashlib.sha1(json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
                        .encode(), usedforsecurity=False).hexdigest()


def label_key(label: str) -> str:
    """His words with the numbers taken out: «2 خبز» and «خبز» are one request."""
    return " ".join(re.sub(r"\d+", " ", match_key(label)).split())


def _aware(at: datetime) -> datetime:
    return at.replace(tzinfo=timezone.utc) if at.tzinfo is None else at


def from_events(since: datetime) -> List[Dict[str, Any]]:
    """His additions to a list or his log since ``since``, as occurrences."""
    found = events.since(events.seq_at(since))
    taken_back: Dict[str, List[datetime]] = {}
    for e in found:
        if e.get("op") == "removed":
            taken_back.setdefault(str(e.get("row")), []).append(_aware(e["at"]))
    out = []
    for e in found:
        if e.get("op") != "added" or e.get("source") not in _BY_HIM:
            continue
        if e.get("coll") not in (_base.ITEMS, _base.ENTRIES):
            continue
        if e.get("kind") in _NOT_ROUTINE or e.get("list") == "habits":
            continue
        after = e.get("after") or {}
        if (after.get("data") or {}).get("repeat") or after.get("recurrence"):
            continue
        at = _aware(e["at"])
        if any(timedelta(0) <= gone - at <= timedelta(minutes=TAKEN_BACK_MIN)
               for gone in taken_back.get(str(e.get("row")), [])):
            continue
        words = label_key(decrypt_field(e.get("label") or ""))
        if not words:
            continue
        where = e.get("list") or e.get("kind")
        out.append({"key": _key("event", e["coll"], where, words), "source": "event", "at": at,
                    "what": {"name": "add", "args": {"coll": e["coll"], "list": e.get("list"),
                                                     "kind": e.get("kind"), "label": e.get("label")}},
                    "said": None})
    return out


def from_traces(user_id: str, since: datetime) -> List[Dict[str, Any]]:
    """His reads and device commands that worked since ``since``, as occurrences."""
    out = []
    for t in trace_store.tools_between(user_id, since):
        if t["name"] not in _TIMED:
            continue
        args = {k: v for k, v in t["args"].items() if k not in _TIME_ARGS and v not in (None, "")}
        shape = sorted((k, match_key(v) if isinstance(v, str) else v) for k, v in args.items())
        out.append({"key": _key("tool", t["name"], shape), "source": "tool", "at": _aware(t["at"]),
                    "what": {"name": t["name"], "args": args}, "said": t.get("request") or None})
    return out


def _steady(occ: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """The first time each day, when there are `REPEATS` days or more within the spread: the
    median minute of the day and the times; else None."""
    first: Dict[Any, datetime] = {}
    for o in occ:
        local = o["at"].astimezone(USER_TZ)
        if local.date() not in first or local < first[local.date()]:
            first[local.date()] = local
    if len(first) < REPEATS:
        return None
    minutes = [t.hour * 60 + t.minute for t in first.values()]
    if max(minutes) - min(minutes) > TIME_SPREAD_MIN:
        return None
    return {"minute": int(median(minutes)), "seen": sorted(t.astimezone(timezone.utc) for t in first.values())}


def _weekday(local: datetime) -> int:
    """1 Sunday … 7 Saturday (`kinds`)."""
    return (local.weekday() + 1) % 7 + 1


def find(occurrences: List[Dict[str, Any]], now: datetime) -> List[Dict[str, Any]]:
    """The routines among the occurrences: {key, source, what, said, cadence, weekday, at, seen}."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for o in occurrences:
        groups.setdefault(o["key"], []).append(o)
    out = []
    for key, occ in groups.items():
        daily = _steady([o for o in occ if now - o["at"] <= timedelta(days=DAILY_DAYS)])
        cadence, weekday, beat = ("daily", None, daily) if daily else ("weekly", None, None)
        if beat is None:
            by_day: Dict[int, List[Dict[str, Any]]] = {}
            for o in occ:
                if now - o["at"] <= timedelta(days=WEEKLY_DAYS):
                    by_day.setdefault(_weekday(o["at"].astimezone(USER_TZ)), []).append(o)
            for day, those in sorted(by_day.items(), key=lambda kv: -len(kv[1])):
                beat = _steady(those)
                if beat:
                    weekday = day
                    break
        if beat is None:
            continue
        last = max(occ, key=lambda o: o["at"])
        minute = beat["minute"]
        if last["source"] == "tool" and last["what"]["name"] in tasks.READ_TOOLS:
            minute -= READ_AHEAD_MIN    # the answer is ready when he usually asks
        minute = (int(round(minute / 5.0)) * 5) % (24 * 60)
        out.append({"key": key, "source": last["source"], "what": last["what"],
                    "said": next((o["said"] for o in sorted(occ, key=lambda o: o["at"], reverse=True)
                                  if o.get("said")), None),
                    "cadence": cadence, "weekday": weekday,
                    "at": f"{minute // 60:02d}:{minute % 60:02d}", "seen": beat["seen"]})
    return out


def proposal(routine: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
    """The existing tool and arguments that would do it on its own ({tool, args}; its time is
    set on the yes, `suggestion_when`), or None when nothing can."""
    from app.brain import tools_tasks
    from app.utils import flags

    name, args = routine["what"]["name"], dict(routine["what"]["args"])
    if name in tasks.READ_TOOLS:
        if not flags.on(tasks.SWITCH, user_id) or tools_tasks._check_allowed(name, user_id):
            return None
        words = " ".join(str(routine.get("said") or "").split()) or described(routine)
        return {"tool": "task_create", "args": {
            "title": words[:60], "instructions": words,
            "every_minutes": 1440 if routine["cadence"] == "daily" else 7 * 1440,
            "check_tool": name, "check_args": args, "tools": [name]}}
    if name == "device_control":
        value = args.get("value") or args.get("action")
        if not args.get("device") or not value:
            return None
        return {"tool": "schedule", "args": {"kind": "reminder", "text": str(args["device"]),
                                             "device": str(args["device"]), "value": str(value)}}
    if name == "add":
        label = decrypt_field(args.get("label") or "")
        return {"tool": "schedule", "args": {"kind": "reminder",
                                             "text": lang.say("routine_reminder_add", what=label)}}
    return None


def described(routine: Dict[str, Any]) -> str:
    """The request in his language when his own words were not kept: «الطقس رام الله»."""
    name, args = routine["what"]["name"], routine["what"]["args"]
    if name == "add":
        return decrypt_field(args.get("label") or "")
    shown = " ".join(str(v) for v in args.values() if isinstance(v, (str, int, float)))
    return lang.say(f"routine_tool_{name}", args=shown).strip()


def automated(p: Dict[str, Any]) -> bool:
    """Whether it is already done on its own: a running task with the same check, a repeating
    command to the same device, or a repeating reminder with the same words."""
    args = p["args"]
    if p["tool"] == "task_create":
        probe = {"tool": args["check_tool"], "args": args["check_args"]}
        return any((r.get("payload") or {}).get("probe") == probe for r in tasks.running())
    if args.get("device"):
        want = (match_key(args["device"]), match_key(args["value"]))
        return any(s.get("recurrence") and (match_key((s.get("payload") or {}).get("device") or ""),
                                            match_key(str((s.get("payload") or {}).get("value") or ""))) == want
                   for s in schedules.list_schedules("scene", status="pending"))
    words = label_key(args["text"])
    return any(s.get("recurrence") and label_key(s.get("text") or "") == words
               for s in schedules.list_schedules("reminder", status="pending"))


def scan(user_id: str, now: Optional[datetime] = None, seconds: float = SCAN_SECONDS) -> Dict[str, int]:
    """His routines found and noted, in his tenant (the caller's context) and his language;
    {events, tools, found, new}. Raises `_OutOfTime` past ``seconds``."""
    now = now or datetime.now(timezone.utc)
    deadline = time.monotonic() + seconds
    since = now - timedelta(days=WEEKLY_DAYS)
    with lang.using(lang.for_user(user_id)):
        evs = from_events(since)
        _check(deadline)
        used = from_traces(user_id, since)
        _check(deadline)
        found = find(evs + used, now)
        new = 0
        for routine in found:
            _check(deadline)
            p = proposal(routine, user_id)
            if p is None or automated(p):
                continue
            new += int(suggestions_store.note(routine, p, now))
    counts = {"events": len(evs), "tools": len(used), "found": len(found), "new": new}
    logger.info("[routines] user=%s events=%d tools=%d found=%d new=%d", user_id,
                counts["events"], counts["tools"], counts["found"], counts["new"])
    return counts


# ── the minute runner's part: whom to scan tonight ──────────────────────────

def accounts_to_scan(mongo_db, now: Optional[datetime] = None) -> List[str]:
    """Accounts with the switch on and something to read: a log (`sandy_event_seq`, one row per
    user, `_id` his id) or a turn in the last day. A raw read across users: only ids leave."""
    from app.utils import flags
    if mongo_db is None:
        return []
    now = now or datetime.now(timezone.utc)
    try:
        # بلا سقف: one counter row per account, ids only; a cap would leave accounts unscanned.
        ids = {str(d["_id"]) for d in mongo_db[events.COUNTERS].find({}, {"_id": 1})}
        ids |= {str(u) for u in mongo_db[trace_store.COLLECTION].distinct(
            "user_id", {"at": {"$gte": now - timedelta(days=1)}}) if u}
    except PyMongoError as exc:  # one failed read waits for the next minute
        logger.warning("[routines] accounts not read: %s", exc)
        return []
    return sorted(uid for uid in ids if uid and flags.on(SWITCH, uid))


def _claim(mongo_db, user_id: str, day: str) -> bool:
    """This night's scan of his, once across workers and servers: a conditional write."""
    done = mongo_db["sandy_users"].update_one({"_id": user_id, "routine_scanned": {"$ne": day}},
                                              {"$set": {"routine_scanned": day}})
    return done.modified_count == 1


def scan_due(mongo_db, now: Optional[datetime] = None) -> int:
    """Scan the accounts whose clock reads `SCAN_HOUR` and that were not scanned today, at most
    `ACCOUNTS_A_MINUTE`; how many were."""
    now = now or datetime.now(timezone.utc)
    done = 0
    for uid in accounts_to_scan(mongo_db, now):
        if done >= ACCOUNTS_A_MINUTE:
            break
        profile = {"chat_id": uid, "user_id": uid, "relation": "user", "permissions": "all"}
        with active_user_profile_context(profile):
            local = now.astimezone(USER_TZ)
            if local.hour != SCAN_HOUR or not _claim(mongo_db, uid, local.date().isoformat()):
                continue
            done += 1
            try:
                scan(uid, now)
            except _OutOfTime:
                logger.warning("[routines] user=%s ran out of time; again next night", uid)
            except (PyMongoError, ValueError, KeyError, TypeError) as exc:  # one account never stops the tick
                logger.warning("[routines] user=%s failed: %s", uid, exc)
                with trace_store.background(uid, "routine_scan"):
                    trace_store.note_error(f"routine scan: {type(exc).__name__}")
    return done

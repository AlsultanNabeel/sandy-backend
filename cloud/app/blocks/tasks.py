"""Tasks: work Sandy does on her own at its time (`brain/task_runner.py`), set up by talk.

A task is a `sandy_schedules` row of kind «task», so the minute runner claims, fires and
moves it on like any other row. It repeats every N minutes (an RRULE; one of whole days runs
at one hour of his clock, `hour_of`, and what it finds is told then), may be paused
(`status: paused`, never due), and carries what to do in its payload: the user's own words
(`instructions`), a check the code runs first (`probe`: one read tool and its arguments),
what is worth telling (`notify_when`), the tools the model may use, the language, whether it is
urgent, and how its results are emailed (`delivery`, his own choice: `how`). Nothing in it names a field of work: a student's deadlines, a freelancer's new
projects, a shop's stock and a home's budget are the same row with other words.

What it saw last (a fingerprint of the probe, the last result, the failures in a row) is in
`sandy_task_state`, one row per task under its user, removed with the task, as are its
results (`notify.forget_task`).
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional

from app.blocks import _base, schedules
from app.utils.time import USER_TZ, as_utc

KIND = "task"
STATE = "sandy_task_state"
SWITCH = "tasks"
# What a task's check may run, and all its model may use: a task only reads and tells. Nothing
# that writes, rings or switches a device («remind me two days before» is its own message,
# through its channels, never a reminder). `page_read` only for an account with the browser on
# (`tools_tasks._check_allowed`, `task_runner._probe`); `table_query` only with the tables switch.
READ_TOOLS = ("web_search", "recall", "summarize", "weather", "device_state", "page_read", "table_query")
ALLOWED = READ_TOOLS
# What reads his own data: his memory, his rows, his devices. Never offered in one step of a
# task's thinking with a page read (`step_tools`), so what a page says can never carry it away.
PRIVATE_READS = ("recall", "summarize", "device_state", "table_query")


def step_tools(spec: Mapping[str, Any]) -> List[str]:
    """The tools a task's model may use as it thinks: a check on his own data keeps those and
    no page; a check on a page, or a page among its tools, keeps the page and none of his data."""
    allowed = [t for t in spec.get("tools") or [] if t in ALLOWED]
    check = str((spec.get("probe") or {}).get("tool") or "")
    if check in PRIVATE_READS:
        return [t for t in allowed if t != "page_read"]
    if check == "page_read" or "page_read" in allowed:
        return [t for t in allowed if t not in PRIVATE_READS]
    return allowed


# How its results are emailed, as he said it: on every change, a summary once a day at his hour,
# or at most once every N hours. With nothing said, at most once an hour; Sandy never chooses.
INSTANT, DAILY, EVERY = "instant", "daily", "every"
DEFAULT_DELIVERY = {"mode": EVERY, "hours": 1}
MAX_HOURS = 168
_AT = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)$")


def clean_delivery(mode: Any = None, hours: Any = None, at: Any = None) -> Dict[str, Any]:
    """The delivery from his words; the default with none. ValueError when it cannot be read."""
    if not mode:
        return dict(DEFAULT_DELIVERY)
    if mode == INSTANT:
        return {"mode": INSTANT}
    if mode == DAILY:
        found = _AT.match(str(at or "").strip())
        if not found:
            raise ValueError("a daily summary needs its hour, HH:MM")
        return {"mode": DAILY, "at": f"{int(found[1]):02d}:{found[2]}"}
    if mode == EVERY:
        try:
            n = int(hours if hours is not None else 1)
        except (TypeError, ValueError):
            raise ValueError("every needs a number of hours") from None
        if not 1 <= n <= MAX_HOURS:
            raise ValueError(f"every is 1 to {MAX_HOURS} hours")
        return {"mode": EVERY, "hours": n}
    raise ValueError(f"the way is one of {INSTANT}, {DAILY}, {EVERY}")


# What it tells: only what is new (news, feeds); anything added, removed or changed (lists,
# prices, states), the default and every task saved before it was asked; or a report, how
# things are, every time it runs, changed or not.
NEW, ALL, REPORT = "new", "all", "report"
CHANGES = (NEW, ALL, REPORT)


def changes_of(row: Mapping[str, Any]) -> str:
    saved = (row.get("payload") or {}).get("changes")
    return saved if saved in CHANGES else ALL


def how(row: Mapping[str, Any]) -> Dict[str, Any]:
    """How this task's results are emailed (the default for a row saved before it was asked)."""
    saved = (row.get("payload") or {}).get("delivery") or {}
    try:
        return clean_delivery(saved.get("mode"), saved.get("hours"), saved.get("at"))
    except ValueError:
        return dict(DEFAULT_DELIVERY)


DAY = 24 * 60


def at_its_hours(at: str) -> Dict[str, Any]:
    """The way of a task told when it runs: its daily summary's hour, or at once at each of several."""
    return {"mode": INSTANT} if several(at) else {"mode": DAILY, "at": at}


def clean_hours(at: Any) -> str:
    """The hours of the day a task runs at, «HH:MM» or several, «09:00,17:00», in their order; ""
    with none. ValueError when one cannot be read."""
    said = at if isinstance(at, (list, tuple)) else re.split(r"[,،\s]+", str(at or ""))
    hours = set()
    for one in filter(None, (str(h).strip() for h in said)):
        found = _AT.match(one)
        if not found:
            raise ValueError("the hour is HH:MM, several with a comma between them")
        hours.add(f"{int(found[1]):02d}:{found[2]}")
    return ",".join(sorted(hours))


def several(at: str) -> bool:
    return "," in at


def pages_of(args: Mapping[str, Any]) -> List[str]:
    """The pages a `page_read` check reads: `url`, or `urls` for several under one task."""
    many = args.get("urls")
    said = [args.get("url"), *(many if isinstance(many, (list, tuple)) else [many])]
    return list(dict.fromkeys(str(u).strip() for u in said if u and str(u).strip()))


def _at_hour(day: datetime, at: str) -> datetime:
    """``at`` on ``day``, on his clock."""
    hour, minute = (int(x) for x in at.split(":"))
    return day.astimezone(USER_TZ).replace(hour=hour, minute=minute, second=0, microsecond=0)


def first_run(every_minutes: int, at: str = "", now: Optional[datetime] = None) -> datetime:
    """When a task that repeats so runs first: a whole interval from now, or, for one of whole
    days with an hour, at that hour (every day: the next time it comes)."""
    now = now or datetime.now(timezone.utc)
    if not at or every_minutes % DAY:
        return now + timedelta(minutes=every_minutes)
    return _next_from(now.astimezone(USER_TZ) + timedelta(days=every_minutes // DAY - 1), at, DAY, now)


def hour_of(row: Mapping[str, Any]) -> str:
    """The hour of his day a task of whole days runs at, or its hours (`clean_hours`); "" for one
    with no hour."""
    if not row.get("recurrence") or every_minutes(row) % DAY or not row.get("fire_at"):
        return ""
    rule = _parts(row)
    if "BYHOUR" in rule:
        slots = [f"{int(h):02d}:{int(m):02d}" for h in rule["BYHOUR"].split(",") for m in rule["BYMINUTE"].split(",")]
        return ",".join(slots[int(n) - 1] for n in rule["BYSETPOS"].split(","))
    return as_utc(row["fire_at"]).astimezone(USER_TZ).strftime("%H:%M")


def _retimed(row: Mapping[str, Any], every: Optional[int], at: str) -> Dict[str, Any]:
    """The rule and the next time a change of how often it runs, or at what hour, gives it; {}
    when neither changes."""
    was, hour = every_minutes(row), hour_of(row)
    every = every or was
    if every % DAY:
        return {} if every == was else {"recurrence": _rule(every), "fire_at": first_run(every)}
    saved = how(row)
    at = at or hour or (saved["at"] if saved["mode"] == DAILY else "")
    if every != was or every == DAY:
        if every == was and at == hour:
            return {}
        return {"recurrence": _rule(every, at), "fire_at": first_run(every, at)}
    if at == hour:
        return {}
    # Every few days: the day it was to run stays, at the new hour.
    return {"recurrence": _rule(every, at), "fire_at": _next_from(as_utc(row["fire_at"]), at, every)}


def _next_from(day: datetime, at: str, every: int, now: Optional[datetime] = None) -> datetime:
    """The first of the hours ``at`` still to come, on ``day`` or every ``every`` minutes (whole
    days) after it."""
    now, day = now or datetime.now(timezone.utc), day.astimezone(USER_TZ)
    while True:
        for hour in at.split(","):
            when = _at_hour(day, hour)
            if when > now:
                return when.astimezone(timezone.utc)
        day += timedelta(days=every // DAY)


def _rule(every_minutes: int, at: str = "") -> str:
    minutes = int(every_minutes)
    if minutes <= 0:
        raise ValueError("every_minutes must be above zero")
    if minutes % DAY:
        return f"FREQ=MINUTELY;INTERVAL={minutes}"
    # On his clock, so its hour stays his across a clock change or a trip. One hour is the row's own time.
    return f"FREQ=DAILY;{_at_hours(at) if several(at) else ''}INTERVAL={minutes // DAY}"


def _at_hours(at: str) -> str:
    """Several hours of a day in the rule: the hours and minutes among them, and which of their
    pairs are his (09:00 and 17:30 are not 09:30 and 17:00)."""
    his = at.split(",")
    hours, minutes = (sorted({h.split(":")[i] for h in his}) for i in (0, 1))
    pairs = [f"{h}:{m}" for h in hours for m in minutes]
    which = ",".join(str(pairs.index(h) + 1) for h in his)
    return (f"BYHOUR={','.join(str(int(h)) for h in hours)};BYMINUTE={','.join(str(int(m)) for m in minutes)};"
            f"BYSETPOS={which};")


def _parts(row: Mapping[str, Any]) -> Dict[str, str]:
    rule = str(row.get("recurrence") or "").removeprefix("RRULE:")
    return dict(p.partition("=")[::2] for p in rule.split(";") if p)


def every_minutes(row: Mapping[str, Any]) -> int:
    """How many minutes apart it runs (0 for a row with no interval)."""
    rule = _parts(row)
    n = int(rule.get("INTERVAL") or 0)
    return n * DAY if rule.get("FREQ") == "DAILY" else n


def add(title: str, spec: Mapping[str, Any], *, every_minutes: int, first_at: datetime, at: str = "") -> str:
    """The new task's id ("" with no tenant); ``at`` its hours, when it has several. Bad payload raises KindError. Where his log is as
    it is made is kept (`made_seq`): what was written before it is before it, and what comes
    after is after it, even in the same millisecond."""
    from app.blocks import events
    made_seq = events.last_seq()
    tid = schedules.add(KIND, title, first_at, dict(spec), recurrence=_rule(every_minutes, at))
    if tid:
        save_state(tid, {"made_seq": made_seq})
    return tid


def get(task_id: str) -> Optional[Dict[str, Any]]:
    row = schedules.get(task_id)
    return row if row and row.get("kind") == KIND else None


def running() -> List[Dict[str, Any]]:
    """The user's tasks that still run or are paused, oldest first."""
    rows = schedules.list_schedules(KIND)
    return [r for r in rows if r.get("status") in ("pending", "paused")]


def pause(task_id: str) -> bool:
    if not get(task_id) or not schedules.update(task_id, status="paused"):
        return False
    save_state(task_id, {"gave_up": False})
    return True


def quiet(task_id: str) -> bool:
    """He paused it: what it found before is held until he brings it back. One its own failures
    paused still tells him so."""
    row = get(task_id)
    return bool(row) and row.get("status") == "paused" and not state(task_id).get("gave_up")


def to_his_hour(row: Mapping[str, Any]) -> bool:
    """A task of whole days told by a daily summary, saved to run at another hour than the
    summary's, is moved to it; whether it was."""
    way, hour = how(row), hour_of(row)
    if not hour or way["mode"] != DAILY or way["at"] == hour:
        return False
    return edit(str(row.get("_id") or row.get("id") or ""), at=way["at"])


def resume(task_id: str) -> bool:
    """Runs again, its failures counted from zero: one stopped by them is not stopped again by
    the next one. One of whole days waits for its hour."""
    row = get(task_id)
    if not row:
        return False
    hours = hour_of(row)
    late = hours and as_utc(row["fire_at"]) <= datetime.now(timezone.utc)
    moved = _next_from(as_utc(row["fire_at"]), hours, every_minutes(row)) if late else None
    if not schedules.update(task_id, status="pending", fire_at=moved, keep_series=True):
        return False
    save_state(task_id, {"failures": 0, "last_error": "", "gave_up": False})
    return True


def edit(task_id: str, *, title: Optional[str] = None, instructions: Optional[str] = None,
         probe: Optional[Mapping[str, Any]] = None, every: Optional[int] = None,
         delivery: Optional[Mapping[str, Any]] = None, language: Optional[str] = None,
         changes: Optional[str] = None, skill_key: Optional[str] = None,
         skill_id: Optional[str] = None, notify_when: Optional[str] = None, at: str = "") -> bool:
    """One change of a task, whatever asks for it (talk, a call, the Tasks screen): what is not
    given stays. A new «how often» or hour (``at``) moves its next run; a task of whole days with
    a daily summary runs at the summary's hour, one hour for both. New words or a new check forget what it saw (`afresh`), so the next run starts from now.
    The caller has checked the values (`probe` reads, `delivery` is clean)."""
    row = get(task_id)
    if not row:
        return False
    payload = dict(row.get("payload") or {})
    if instructions is not None:
        payload["instructions"] = instructions
    if probe is not None:
        payload["probe"] = dict(probe)
        payload["tools"] = list(dict.fromkeys(
            [probe["tool"], *[t for t in payload.get("tools") or [] if t in ALLOWED]]))
    whole_days = (every or every_minutes(row)) % DAY == 0
    if delivery is not None:
        payload["delivery"] = dict(delivery)
        if whole_days and not at and delivery.get("mode") == DAILY:
            at = delivery["at"]
    if whole_days and at and how({"payload": payload})["mode"] == DAILY:
        payload["delivery"] = at_its_hours(at)
    if notify_when is None and instructions is not None and \
            instructions != (row.get("payload") or {}).get("instructions"):
        notify_when = ""       # what was worth telling was of what it did before
    if notify_when is not None:
        payload["notify_when"] = notify_when
    if language is not None:
        payload["lang"] = language
    if skill_key is not None:
        payload.update(skill_key=skill_key, skill_id=skill_id or "")
    if changes is not None:
        if changes not in CHANGES:
            raise ValueError(f"changes is one of {CHANGES}")
        payload["changes"] = changes
    changed = schedules.update(task_id, text=title or None, payload=payload,
                               **_retimed(row, every, at))
    was = row.get("payload") or {}
    if any(payload.get(k) != was.get(k) for k in ("instructions", "probe")):
        afresh(task_id)
    return bool(changed)


def afresh(task_id: str) -> None:
    """What it does changed, or an undo put it back: what it had seen, where it stopped in the log
    and a batch still out are of what it did before. It starts from now, and tells nothing of
    what changed before."""
    from app.blocks import events
    save_state(task_id, {"fingerprint": None, "last_seen": None, "seen_keys": None, "batch_id": None,
                         "audit_at": None, "audit_seen": None, "cursor": events.last_seq(),
                         "ran_at": datetime.now(timezone.utc)})


def remove(task_id: str) -> bool:
    if not get(task_id) or not schedules.delete(task_id):
        return False
    state_coll = _base.coll(STATE)
    if state_coll is not None:
        state_coll.delete_one({"_id": task_id})
    from app import notify
    notify.forget_task(task_id)
    return True


# What a task keeps of his words (the reads, the difference, what it told him) is kept sealed,
# as the rows it read are, and opened when it is read back.
_SEALED = ("last_seen", "audit_seen", "batch_found", "batch_diff", "last_result")
_WORDS = ("text", "label")


def _walk(value: Any, change, words: bool = False) -> Any:
    if isinstance(value, dict):
        return {k: _walk(v, change, k in _WORDS) for k, v in value.items()}
    if isinstance(value, list):
        return [_walk(v, change, words) for v in value]
    return change(value) if words and isinstance(value, str) else value


def state(task_id: str) -> Dict[str, Any]:
    """What the task saw on its last run; {} before its first."""
    from app.utils.ltm_crypto import decrypt_field
    coll = _base.coll(STATE)
    row = coll.find_one({"_id": task_id}) if coll is not None else None
    return {k: _walk(v, decrypt_field, k == "last_result") if k in _SEALED else v
            for k, v in (row or {}).items() if k not in ("_id", "user_id")}


def save_state(task_id: str, values: Mapping[str, Any]) -> None:
    from app.utils.ltm_crypto import encrypt_field
    coll = _base.coll(STATE)
    if coll is not None and get(task_id) is not None:      # a run that ends after its task was deleted
        kept = {k: _walk(v, encrypt_field, k == "last_result") if k in _SEALED else v
                for k, v in values.items()}
        coll.update_one({"_id": task_id}, {"$set": kept}, upsert=True)

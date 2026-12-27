"""Once-a-minute runner for due `sandy_schedules` rows (§2.12): everything that fires. Due
reminders are also fired every REMINDER_TICK_S seconds, so they ring on time.

Each due row is claimed with a compare-and-set on (status "pending", its fire_at, its
claim): the claim marks it being fired (`claimed_until`, CLAIM_LEASE ahead, and
`fire_tries`) and leaves it pending, so every screen and count still reads it as
pending. Only the worker whose update matched fires it, so two workers or two dynos
never fire the same row twice. Once fired it is settled: a one-off moves to "sent", a
recurring one to its next RRULE time. A worker killed in between (a restart, a deploy)
leaves the claim to lapse and the row is fired on a later tick; a row claimed
MAX_FIRE_TRIES times without settling is marked "failed", so a broken one never rings for
ever. What firing means per kind:

  reminder         the phone rings it locally from GET /api/schedules and says so
                   (`schedules.arm`); APNs, when configured, goes only to the user's
                   phones that did not arm it, with the phone's reminder category and
                   keys so «later» and «done» work on it; the user's robot, when it is
                   on, plays the alert and shows the reminder on its face (only the face
                   in quiet hours, or in a focus session it was not asked to break); late by
                   > 15 min (the server was away): the push says when it was due, no ring.
  scene            a scene's timed revert (`scene_store.apply_scene` writes it), or a device's
                   command he set for later, sent through `scene_store._actuate`; a miss retries
                   a minute later, up to MAX_TIMER_TRIES, and then he is told by a push.
  daily_nudge,
  summary_nudge    push text only; "failed" when no device took it.
  weekly_summary   his week told (`features/weekly_summary.py`) by email and push; ok when one took
                   it, or when there was nothing to tell; "failed" when neither did.
  task             work Sandy does on her own (`brain/task_runner.py`): its run's failures are
                   its own, and it never rings; the row moves to its next time.
  message_to_future_self  not here: delivered into the next chat reply (`brain/future.py`).

Not a row: each tick also moves every focus session whose phase is over (`_move_focus`), so
the robot rings the break and the end on time, and sends his robots' faces a small move now
and then while nothing runs (`_idle_life`).
"""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timedelta, timezone, tzinfo
from typing import Any, Dict, List, Optional, Tuple

from dateutil.rrule import rrulestr
from pymongo.errors import PyMongoError

from app.blocks import _base, schedules
from app.features import notify_prefs, push_tokens_store
from app.brain import lang
from app.services import apns
from app.services.crew import Crew
from app.utils import stopping
from app.utils.time import USER_TZ, as_utc, zone_for
from app.utils.user_profiles import active_user_profile_context, as_user

logger = logging.getLogger(__name__)

RUNNABLE = ("task", "reminder", "scene", "daily_nudge", "summary_nudge", "weekly_summary")
# The phone's own reminder category and keys (NotificationManager.reminderCategory & co.).
REMINDER_CATEGORY = "SANDY_REMINDER"
# A reminder this late is news of one he missed, not a ring: it says when it was due.
LOOKBACK_MIN = 15
MAX_PER_TICK = 50
# How long a claim holds a row: firing takes seconds; past this the worker is taken as gone.
CLAIM_LEASE = timedelta(minutes=5)
# A task asks the model and the web, and can take longer than that.
TASK_LEASE = timedelta(minutes=20)
MAX_FIRE_TRIES = 3
# The reminders' own tick. The minute tick counts from the worker's boot, not the clock, so a
# reminder at 10:00:00 rang on the robot up to a minute after the phone; this one runs every
# few seconds and fires reminders only, so the rest of the minute's work is not read as often.
REMINDER_TICK_S = 5
REMINDER_ONLY = ("reminder",)
TASK_ONLY = ("task",)
QUICK = tuple(k for k in RUNNABLE if k not in TASK_ONLY)
FOCUS = ("focus",)          # not rows: the phases that are over (`_move_focus`)
UPKEEP = ("upkeep",)        # nor these: the steps of `run_upkeep`, each by its name
# Who does each tick's work, accounts side by side (`crew`): no account waits on another's slow
# push, robot or task. The reminders' tick goes on soonest, being the one he hears the clock by.
CREWS = {REMINDER_ONLY: Crew("reminders", 6, 3), QUICK: Crew("schedules", 4, 20), TASK_ONLY: Crew("tasks", 2, 20),
         FOCUS: Crew("focus", 2, 20), UPKEEP: Crew("upkeep", 2, 50)}
# How long a reminder stays on her face. A `text:` line has no expiry on the board, so the
# server takes it down; only if it is still the last thing put on that screen.
FACE_HOLD_S = 30
# A board with this draws a reminder as a note (`sandy_screen.c::screen_show_note`): her small
# face on top, the reminder and its time in a bubble under it, gone by itself after its hold.
NOTE_CAPABILITY = "screen_note"
# The server's tidy-up dismiss of a note waits this long past the board's own, so it never cuts
# her leaving short; it is sent only if the note is still what that screen shows.
NOTE_GRACE_S = 5

_started = False
_scheduler = None
# When each tick last went through whole (`time.monotonic`), and how old it may be before the
# reminders count as dead (`health`). A tick of tasks runs their model calls, so it gets longest.
_ticked: Dict[str, float] = {}
STALE_AFTER_S = {"reminders": 120, "schedules": 15 * 60, "tasks": 60 * 60}


def _due_query(now: datetime, kinds: Tuple[str, ...] = RUNNABLE) -> Dict[str, Any]:
    return {"status": "pending", "kind": {"$in": list(kinds)}, "fire_at": {"$lte": now},
            "$or": [{"claimed_until": None}, {"claimed_until": {"$lte": now}}]}


def users_with_due(mongo_db, now: Optional[datetime] = None,
                   kinds: Tuple[str, ...] = RUNNABLE) -> List[str]:
    """Owners with a due row (raw cross-tenant read; only ids leave)."""
    if mongo_db is None:
        return []
    try:
        ids = mongo_db[_base.SCHEDULES].distinct(
            "user_id", _due_query(now or datetime.now(timezone.utc), kinds))
    except Exception as exc:  # noqa: BLE001 — one failed scan waits for the next tick
        logger.warning("[schedules] due scan failed: %s", exc)
        return []
    return [str(u) for u in ids if u]


# A rule of elapsed time («every 60 minutes»), counted on the universal clock: on the user's,
# minutes added inside the hour a clock goes back land on its first pass, an hour early.
_ELAPSED = ("FREQ=SECONDLY", "FREQ=MINUTELY", "FREQ=HOURLY")


def next_occurrence(recurrence: str, first: datetime, after: datetime,
                    zone: tzinfo = USER_TZ) -> Optional[datetime]:
    """First occurrence of the RRULE (anchored at ``first``, the series' start,
    `schedules.series_anchor`) strictly after ``after``; None when it ended."""
    # Anchored in local time so "every day at 8" survives DST changes.
    start = first.astimezone(zone)
    rule = rrulestr(schedules.month_end_rule(recurrence, start).removeprefix("RRULE:"), dtstart=start)
    nxt = rule.after(after.astimezone(zone), inc=False)
    return nxt.astimezone(timezone.utc) if nxt else None


def _next_time(doc: Dict[str, Any], now: datetime) -> Optional[datetime]:
    rule = str(doc.get("recurrence") or "")
    if not rule:
        return None
    try:
        if any(f in rule for f in _ELAPSED):
            # Counted on from its own time, not a wall time that a clock change makes ambiguous.
            return next_occurrence(rule, as_utc(doc["fire_at"]), now, zone=timezone.utc)
        return next_occurrence(rule, schedules.series_anchor(doc), now)
    except (ValueError, TypeError) as exc:
        logger.warning("[schedules] bad recurrence on %s: %s", doc.get("_id"), exc)
        return None


def _repeat_now(coll, doc: Dict[str, Any]) -> Dict[str, Any]:
    """The fired row with its repeat as it is now: he may have changed it while the row fired (a
    task runs for minutes), and the old one would settle a new repeat as a one-off."""
    row = coll.find_one({"_id": doc["_id"]}, {"recurrence": 1, "series_start": 1}) or doc
    return {**doc, **{k: row.get(k) for k in ("recurrence", "series_start")}}


def _claim(coll, doc: Dict[str, Any], now: datetime) -> Optional[datetime]:
    """The atomic claim: the lease it holds the row until, or None when another worker
    has it, or when the row has been claimed MAX_FIRE_TRIES times and never settled
    (then it is marked failed)."""
    held = {"_id": doc["_id"], "status": "pending", "fire_at": doc["fire_at"],
            "claimed_until": doc.get("claimed_until")}
    tries = int(doc.get("fire_tries") or 0) + 1
    if tries > MAX_FIRE_TRIES:
        res = coll.update_one(held, {"$set": {"status": "failed", "last_error": "never finished firing"},
                                     "$unset": {"claimed_until": "", "fire_tries": ""}})
        if res.modified_count:
            logger.warning("[schedules] %s %s claimed %d times and never settled; marked failed",
                           doc["kind"], doc["_id"], MAX_FIRE_TRIES)
        return None
    lease = now + (TASK_LEASE if doc.get("kind") in TASK_ONLY else CLAIM_LEASE)
    res = coll.update_one(held, {"$set": {"claimed_until": lease, "fire_tries": tries}})
    return lease if res.modified_count == 1 else None


def _settle(coll, doc: Dict[str, Any], lease: datetime, change: Dict[str, Any]) -> None:
    """Write the outcome and let the claim go; a claim that lapsed and was taken again is
    not overwritten. A row moving to its next time stays armed only on the phones that hold
    its repeat: one that held just the ring that went (`armed_once`) is pushed the rest."""
    if "fire_at" in change and doc.get("armed_once"):
        change = {**change, "armed_once": [],
                  "armed": [t for t in doc.get("armed") or [] if t not in doc["armed_once"]]}
    coll.update_one({"_id": doc["_id"], "claimed_until": lease},
                    {"$set": change, "$unset": {"claimed_until": "", "fire_tries": ""}})


def _settle_fired(coll, doc: Dict[str, Any], lease: datetime, nxt: Optional[datetime],
                  now: datetime) -> None:
    change: Dict[str, Any] = {"fire_at": nxt} if nxt else {"status": "sent"}
    change["fired_at"] = now
    if doc.get("recurrence") and not doc.get("series_start"):
        # Saved before the start was kept: its count runs from this ring on.
        change["series_start"] = schedules.series_start(doc["fire_at"])
    _settle(coll, doc, lease, change)


def follow_zone(uid: str, old_zone: tzinfo, now: Optional[datetime] = None) -> int:
    """The user's clock moved (`utils/time.note_zone`): every pending repeat is set to its next
    time on the new clock, by the same compare-and-set as a claim. A one-off keeps its moment.
    A row saved before its series' start was kept is anchored first on the clock it was set on."""
    now = now or datetime.now(timezone.utc)
    moved = 0
    try:
        with active_user_profile_context(as_user(uid)):
            coll = _base.coll(_base.SCHEDULES)
            if coll is None:
                return 0
            for doc in list(coll.find({"status": "pending", "recurrence": {"$nin": ["", None]},
                                       "fire_at": {"$gt": now}})):
                start = doc.get("series_start") or as_utc(doc["fire_at"]).astimezone(
                    old_zone).replace(tzinfo=None).isoformat(timespec="seconds")
                nxt = _next_time({**doc, "series_start": start}, now)
                if nxt is None:
                    continue
                res = coll.update_one({"_id": doc["_id"], "status": "pending", "fire_at": doc["fire_at"]},
                                      {"$set": {"fire_at": nxt, "series_start": start,
                                                "armed": [], "armed_once": []}})
                moved += res.modified_count
    except PyMongoError as exc:  # a request is never failed by this; the rows keep their times
        logger.warning("[schedules] zone follow for %s failed: %s", uid, exc)
    return moved


# A push Apple did not take for a passing reason is sent again a minute later, this many times.
PUSH_LATER = "the push did not go out"
MAX_PUSH_TRIES = 4


def _tries(doc: Dict[str, Any]) -> int:
    return int((doc.get("payload") or {}).get("tries") or 0)


def _push(tokens: List[str], text: str, data: Dict[str, Any], silent: bool = False,
          category: Optional[str] = None) -> Tuple[int, int, bool]:
    """(devices tried, devices that took it, whether trying again may deliver it)."""
    tried = took = 0
    later = False
    for token in tokens:
        tried += 1
        ok, status = apns.send(token, lang.say("push_title"), text, data=data, silent=silent,
                               category=category)
        if ok:
            took += 1
        elif status == "gone":
            push_tokens_store.unregister_token(token)
        else:
            later = later or apns.may_pass(status)
    return tried, took, later


def _fire(doc: Dict[str, Any], uid: str, now: datetime) -> Tuple[bool, str]:
    """(ok, error). Raises only on a bug; the caller marks that "failed"."""
    kind, text = doc["kind"], str(doc.get("text") or "")
    data = {"kind": kind, "schedule_id": doc["_id"]}
    late = as_utc(doc["fire_at"]) < now - timedelta(minutes=LOOKBACK_MIN)
    if kind == "task":
        # Its own work, and its own failures (`brain/task_runner.py`): the row moves on.
        from app.brain import task_runner
        task_runner.run(doc, uid)
        return True, ""
    if kind == "scene":
        # Import here: scene_store pulls in the device stack (C9).
        from app.features.scene_store import _actuate
        payload = doc.get("payload") or {}
        r = _actuate([{"device": payload.get("device", ""), "value": payload.get("value", "")}])
        return (True, "") if r["sent"] else (False, "device missed")
    if kind == "weekly_summary":
        return _weekly(doc, uid, now)
    if kind == "reminder" and not late and not _tries(doc):   # a push tried again rings once
        _ring_robot(uid, text, now, doc)
    if not apns.is_configured():
        # A reminder still rings on the phone; a push-only nudge reached no one.
        return (True, "") if kind == "reminder" else (False, "apns not configured")
    if kind == "reminder" and late:
        from app.brain import when
        text = lang.say("reminder_late", text=text, time=when.said(doc["fire_at"]))
    # The user's switches: a kind turned off is settled without a push; quiet hours push silently.
    wanted, silent = notify_prefs.push_rule(uid, kind, now)
    if not wanted:
        return True, ""
    tokens = push_tokens_store.tokens_for_user(uid)
    category = None
    if kind == "reminder":
        # A phone that scheduled it rings it itself; the push is for the others.
        armed = set(doc.get("armed") or [])
        tokens = [t for t in tokens if t not in armed]
        payload = doc.get("payload") or {}
        data.update({"reminder_id": doc["_id"], "reminder_recurrence": str(doc.get("recurrence") or ""),
                     "alarm": "1" if payload.get("important") else "0",
                     "alarm_focus": "1" if payload.get("break_focus") else "0"})
        category = REMINDER_CATEGORY
    tried, took, later = _push(tokens, text, data, silent=silent, category=category)
    if took or (kind == "reminder" and not tried):
        return True, ""
    return False, PUSH_LATER if later else "no device took the push"


def _weekly(doc: Dict[str, Any], uid: str, now: datetime) -> Tuple[bool, str]:
    """His week (`features/weekly_summary.py`) by email and push; its suggestions are offered only
    once one of them took it. Nothing to tell is no failure."""
    from app.features import weekly_summary
    week = weekly_summary.compose(uid, now)
    if week is None:
        return True, ""
    emailed = weekly_summary.email(uid, week)
    took = 0
    wanted, silent = notify_prefs.push_rule(uid, doc["kind"], now)
    if apns.is_configured() and wanted:
        took = _push(push_tokens_store.tokens_for_user(uid), weekly_summary.push_line(week),
                     {"kind": doc["kind"], "schedule_id": doc["_id"]}, silent=silent)[1]
    if not (emailed or took):
        return False, "no channel took it"
    weekly_summary.told(week, now)
    return True, ""


def _ring_robot(uid: str, text: str, now: datetime, doc: Optional[Dict[str, Any]] = None) -> None:
    """A reminder rings on the user's robot too when it is on: the alert melody and the words
    on its face; only the face in the quiet hours, nothing with reminders switched off. A board
    that draws notes gets the reminder with its time under her small face; an older one a line.
    Best effort: the phone is what rings it, so a miss here fails nothing."""
    wanted, silent = notify_prefs.push_rule(uid, "reminder", now)
    if not wanted:
        return
    try:
        # Import here: the device stack pulls in the robot's link (C9).
        from app.features import device_store
        from app.integrations import robot_link
        sends = []
        if not silent and not _held_by_focus(doc):
            sends += [(d, "alert") for d in device_store.devices_on_output("buzzer") if d.get("online")]
        note = _face_note(doc, uid, text) if doc else ""
        sends += [(d, _screen_payload(d, text, note))
                  for d in device_store.devices_on_output("screen") if d.get("online")]
        sends = [(d, device_store.device_address(d), payload) for d, payload in sends]
        sends = [(d, address, payload) for d, address, payload in sends if address]
        if sends:
            client = robot_link.get_robot_link()
            for d, address, payload in sends:
                if client.send_to_device(address, payload) and payload.startswith(("text:", "note:")):
                    # Kept as the screen's state, as any line put up is, so a later one
                    # is seen and not taken down with it.
                    device_store.set_state(d["name"], payload)
                    hold = FACE_HOLD_S + (NOTE_GRACE_S if payload.startswith("note:") else 0)
                    _later(now + timedelta(seconds=hold), _face_done, uid, d["name"], payload)
    except (PyMongoError, OSError, RuntimeError) as exc:  # the robot never fails a reminder
        logger.warning("[schedules] robot ring for %s failed: %s", uid, exc)


def _held_by_focus(doc: Optional[Dict[str, Any]]) -> bool:
    """In a focus session only an alarm he let through it makes a sound; the rest show on her face."""
    from app.features import focus_store
    session = None if ((doc or {}).get("payload") or {}).get("break_focus") else focus_store.active_focus()
    return bool(session) and session.get("phase") != "break"


def _screen_payload(d: Dict[str, Any], text: str, note: str) -> str:
    """The board shows a line only as «text:…», a note as «note:{…}» (`sandy_commands.c`)."""
    if note:
        from app.features import node_store
        node_id = str((d.get("transport") or {}).get("node_id") or "")
        if NOTE_CAPABILITY in ((node_store.get_node(node_id) or {}).get("capabilities") or []):
            return "note:" + note
    return "text:" + _face_text(text)


def _face_note(doc: Dict[str, Any], uid: str, text: str) -> str:
    """The note's JSON: the reminder, the time it was set for on his clock in his words, how
    long it stays, and its row's id, so done on the phone takes it down (`take_off_face`)."""
    at = as_utc(doc["fire_at"]).astimezone(zone_for(uid))
    return json.dumps({"text": _face_text(text), "time": lang.clock(at.hour, at.minute),
                       "hold": FACE_HOLD_S, "id": str(doc["_id"])},
                      ensure_ascii=False, separators=(",", ":"))


def _note_id(state: str) -> str:
    try:
        return str(json.loads(state[len("note:"):]).get("id") or "")
    except (ValueError, AttributeError):
        return ""


def take_off_face(schedule_id: str) -> None:
    """The current tenant's reminder comes off her face when he is done with it on the phone
    (done, snoozed, deleted), if its note is still what a screen shows. Best effort."""
    try:
        from app.features import device_store
        from app.integrations import robot_link
        for d in device_store.devices_on_output("screen"):
            state = str((device_store.get_device(d["name"]) or {}).get("state") or "")
            if not state.startswith("note:") or _note_id(state) != schedule_id:
                continue
            address = device_store.device_address(d)
            if address and robot_link.get_robot_link().send_to_device(address, "dismiss"):
                device_store.set_state(d["name"], "dismiss")
    except (PyMongoError, OSError, RuntimeError) as exc:  # a note left up fails nothing
        logger.warning("[schedules] taking reminder %s off her face failed: %s", schedule_id, exc)


def _later(when: datetime, fn, *args: Any) -> None:
    """A one-off job on the runner's own scheduler; without it (a worker that is not the
    leader) the line just stays, as it did before."""
    scheduler = _scheduler
    if scheduler is None:
        logger.debug("[schedules] no scheduler for a later job; skipped")
        return
    scheduler.add_job(fn, "date", run_date=when, args=list(args), misfire_grace_time=60)


def _face_done(uid: str, name: str, payload: str) -> None:
    """The reminder comes off her face, if it is still what that screen shows."""
    try:
        with active_user_profile_context(as_user(uid)):
            from app.features import device_store
            from app.integrations import robot_link
            d = device_store.get_device(name)
            if not d or d.get("state") != payload:
                return
            address = device_store.device_address(d)
            if address and robot_link.get_robot_link().send_to_device(address, "dismiss"):
                device_store.set_state(name, "dismiss")
    except (PyMongoError, OSError, RuntimeError) as exc:  # a line left up fails nothing
        logger.warning("[schedules] taking the reminder off %s failed: %s", uid, exc)


def _face_text(text: str, limit: int = 250) -> str:
    """The reminder as her face shows it, cut on a character to the screen's byte limit.
    No symbol in front: her font draws Arabic and ASCII only, and an alarm clock glyph
    came out as an empty box."""
    shown = text.strip()
    while len(shown.encode("utf-8")) > limit:
        shown = shown[:-1]
    return shown


def _tell_missed(doc: Dict[str, Any], uid: str, now: datetime) -> None:
    """A device's command that never reached it: he asked for it, so he is told it was not done."""
    wanted, silent = notify_prefs.push_rule(uid, "reminder", now)
    if apns.is_configured() and wanted:
        _push(push_tokens_store.tokens_for_user(uid), lang.say("timer_missed", text=str(doc.get("text") or "")),
              {"kind": doc["kind"], "schedule_id": doc["_id"]}, silent=silent)


def _settle_failure(coll, doc: Dict[str, Any], lease: datetime, nxt: Optional[datetime],
                    error: str, now: datetime) -> bool:
    """Whether that was its last try."""
    # Import here for the same reason as in _fire.
    from app.features.scene_store import MAX_TIMER_TRIES
    most = (MAX_TIMER_TRIES if doc["kind"] == "scene"
            else MAX_PUSH_TRIES if error == PUSH_LATER and nxt is None else 0)
    if most:
        tries = _tries(doc) + 1
        if tries < most:
            _settle(coll, doc, lease, {"fire_at": now + timedelta(minutes=1), "fired_at": now,
                                       "payload.tries": tries, "last_error": error})
            return False
    # A recurring row stays armed for its next time; the error is kept on it.
    change: Dict[str, Any] = ({"fire_at": nxt} if nxt else {"status": "failed"})
    _settle(coll, doc, lease, {**change, "fired_at": now, "last_error": error})
    return True


def run_due(uid: str, now: Optional[datetime] = None,
            kinds: Tuple[str, ...] = RUNNABLE) -> Dict[str, int]:
    """Fire the current tenant's due rows of ``kinds``; {"fired", "failed"}. What it says (a
    push's title) is in the user's own language."""
    with lang.using(lang.for_user(uid)):
        return _run_due(uid, now, kinds)


def _run_due(uid: str, now: Optional[datetime], kinds: Tuple[str, ...]) -> Dict[str, int]:
    now = now or datetime.now(timezone.utc)
    coll = _base.coll(_base.SCHEDULES)
    counts = {"fired": 0, "failed": 0}
    began = time.monotonic()
    if coll is None:
        return counts
    for doc in list(coll.find(_due_query(now, kinds)).sort("fire_at", 1).limit(MAX_PER_TICK)):
        # Held from now, not from the round's start: the rows before it may have taken minutes.
        lease = _claim(coll, doc, now + timedelta(seconds=round(time.monotonic() - began)))
        if lease is None:
            if int(doc.get("fire_tries") or 0) >= MAX_FIRE_TRIES:
                counts["failed"] += 1
            continue
        try:
            ok, error = _fire(doc, uid, now)
        except Exception as exc:  # noqa: BLE001 — one row never stops the tick
            logger.exception("[schedules] %s %s raised", doc["kind"], doc["_id"])
            ok, error = False, type(exc).__name__
        nxt = _next_time(_repeat_now(coll, doc), now)
        if ok:
            counts["fired"] += 1
            _settle_fired(coll, doc, lease, nxt, now)
        else:
            counts["failed"] += 1
            if _settle_failure(coll, doc, lease, nxt, error, now) and doc["kind"] == "scene":
                _tell_missed(doc, uid, now)
    return counts


def run_due_tasks(mongo_db) -> int:
    """The tasks' tick, a job of its own: each one asks the model and the web and can take
    minutes, and behind it the focus rings, the scenes and the held mail of everyone waited."""
    fired = _fire_tenants(mongo_db, None, TASK_ONLY)
    _ticked["tasks"] = time.monotonic()
    return fired


def run_all_due(mongo_db) -> int:
    """One tick over every tenant with something due but its tasks (`run_due_tasks`); returns how
    many fired. Then the focus phases that are over: he is waiting for their bell."""
    total = _fire_tenants(mongo_db, None, QUICK)
    _move_focus(mongo_db)
    _ticked["schedules"] = time.monotonic()
    return total


def run_upkeep(mongo_db) -> None:
    """The minute's work no one waits for, a job of its own, so a slow mail service or model holds
    no scene or bell: what the channels hold for a task's results goes, for each account it may
    (`notify.flush`), the night's scan, what a restart cut off, her idle moves, the night's updates.
    One that is slow or fails keeps none of the others."""
    steps = {"mail": _flush_held, "routines": _scan_routines, "listening": _finish_listening,
             "jobs": _sweep_jobs, "idle": _idle_life, "updates": _night_updates}
    CREWS[UPKEEP].round(steps, lambda name: steps[name](mongo_db) or 0)


def _fire_tenants(mongo_db, now: Optional[datetime], kinds: Tuple[str, ...]) -> int:
    """Every tenant with a due row of ``kinds``, each in its own scope; how many fired in the
    tick's own time (`crew`)."""
    def due(uid: str) -> int:
        with active_user_profile_context(as_user(uid)):
            return run_due(uid, now, kinds)["fired"]
    return CREWS[kinds].round(users_with_due(mongo_db, now, kinds), due)


def run_due_reminders(mongo_db, now: Optional[datetime] = None) -> int:
    """The reminders' tick: only due reminders, fired by the same claim as the minute tick's,
    so the two never ring one twice. Returns how many fired."""
    fired = _fire_tenants(mongo_db, now, REMINDER_ONLY)
    _ticked["reminders"] = time.monotonic()
    return fired


def health() -> Dict[str, Any]:
    """Whether this process still rings his reminders: ``{"ok", "age_s"}``, the seconds since each
    tick last went through, or an account's due work has waited for a worker. Empty where another worker holds the job."""
    from app.utils.process_leader import leads
    if not leads("schedulers"):
        return {}
    now = time.monotonic()
    waits = {crew.name: crew.longest_wait_s() for crew in CREWS.values()}
    age = {name: int(max(now - at, waits.get(name, 0))) for name, at in _ticked.items()}
    return {"ok": _started and all(age.get(n, STALE_AFTER_S[n] + 1) <= STALE_AFTER_S[n] for n in STALE_AFTER_S),
            "age_s": age}


def _move_focus(mongo_db) -> None:
    """Focus phases that are over, moved on time (`focus_store.advance`), so the robot rings
    the break and the end with the phone locked."""
    from app.features import focus_store
    try:
        owners = focus_store.users_with_phase_over(mongo_db)
    except PyMongoError as exc:  # the scan never stops the tick
        logger.warning("[schedules] focus scan failed: %s", exc)
        return
    CREWS[FOCUS].round(owners, lambda uid: focus_store.advance(uid) or 0)


def _idle_life(mongo_db) -> None:
    """A small move on his robots' faces between tasks (`features/idle_life.tick`)."""
    from app.features import idle_life
    idle_life.tick(mongo_db)


def _night_updates(mongo_db) -> None:
    """The robots with an update waiting, told while their owners sleep (`features/ota_night`)."""
    from app.features import ota_night
    ota_night.tick(mongo_db)


def _sweep_jobs(_mongo_db) -> None:
    """Background jobs a restart cut off, ended and told (`features/jobs.sweep`), what waited to
    be said on a call it cut (`inbox.sweep`), and a radio its robot dropped (`radio_store.sweep`)."""
    from app.api.voice_ws import inbox
    from app.features import jobs, radio_store
    try:
        jobs.sweep()
        inbox.sweep()
        radio_store.sweep()
    except PyMongoError as exc:  # the sweep never stops the tick
        logger.warning("[schedules] the jobs sweep failed: %s", exc)


def _finish_listening(mongo_db) -> None:
    """Listening sessions a call left open (the server restarted mid-call), saved."""
    from app.features import listen_store
    listen_store.finish_stale(mongo_db)


def _scan_routines(mongo_db) -> None:
    """The night's routine scan of the accounts whose clock reads its hour (`features/routines`)."""
    from app.features import routines
    try:
        routines.scan_due(mongo_db)
    except PyMongoError as exc:  # the scan never stops the tick
        logger.warning("[schedules] routine scan failed: %s", exc)


def _flush_held(mongo_db) -> None:
    from app import notify
    from app.blocks import tasks
    from app.utils import flags
    for uid in notify.users_with_held(mongo_db):
        if not flags.on(tasks.SWITCH, uid):
            continue
        try:
            with active_user_profile_context(as_user(uid)):
                notify.flush()
        except PyMongoError as exc:  # one account never stops the tick
            logger.warning("[schedules] held results for %s failed: %s", uid, exc)


def start_schedule_runner(mongo_db) -> bool:
    global _started, _scheduler
    if _started:
        return True
    if mongo_db is None:
        return False
    try:
        from apscheduler.schedulers.background import BackgroundScheduler
        _scheduler = BackgroundScheduler(timezone="UTC")
        _scheduler.add_job(
            run_all_due, "interval", minutes=1, args=[mongo_db],
            id="block_schedules", replace_existing=True,
            max_instances=1, coalesce=True, misfire_grace_time=120,
        )
        _scheduler.add_job(
            run_upkeep, "interval", minutes=1, args=[mongo_db], id="upkeep", replace_existing=True,
            max_instances=1, coalesce=True, misfire_grace_time=120,
        )
        _scheduler.add_job(
            run_due_tasks, "interval", minutes=1, args=[mongo_db],
            id="tasks", replace_existing=True,
            max_instances=1, coalesce=True, misfire_grace_time=120,
        )
        _scheduler.add_job(
            run_due_reminders, "interval", seconds=REMINDER_TICK_S, args=[mongo_db],
            id="reminders_on_time", replace_existing=True,
            max_instances=1, coalesce=True, misfire_grace_time=30,
        )
        # The browser's sessions no one holds any more, closed and billed.
        from app.features import browser_sessions
        _scheduler.add_job(
            browser_sessions.sweep, "interval", minutes=1, id="browser_sweep", replace_existing=True,
            max_instances=1, coalesce=True, misfire_grace_time=120,
        )
        # What is failing, told once to whoever it is for (`features/monitor`).
        from app.features import monitor
        _scheduler.add_job(
            monitor.tick, "interval", minutes=monitor.TICK_MIN, id="monitor", replace_existing=True,
            max_instances=1, coalesce=True, misfire_grace_time=120,
        )
        # Whether each curated radio station still plays (`features/radio_health`).
        from app.features import radio_health
        _scheduler.add_job(
            radio_health.check_all, "interval", hours=radio_health.CHECK_HOURS, id="radio_health",
            replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=3600,
        )
        _scheduler.start()
        stopping.when_ending(stop)
        _started = True
        _ticked.update(dict.fromkeys(STALE_AFTER_S, time.monotonic()))
        logger.info("[schedules] started — checking sandy_schedules every minute")
        return True
    except Exception as exc:  # noqa: BLE001
        logger.error("[schedules] failed to start: %s", exc)
        return False


def stop() -> None:
    """The worker is ending: no job starts from here on (one due now runs on the next worker's
    first tick). Left running, it handed jobs to a pool the interpreter had already closed."""
    global _started, _scheduler
    if _scheduler is not None and _scheduler.running:
        _scheduler.shutdown(wait=False)
    for crew in CREWS.values():
        crew.stop()
    _started, _scheduler = False, None

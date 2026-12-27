"""Her tools for reminders and timers: `schedule` (a reminder, a message to his future self, a
device on a timer) and `schedule_update`. Split from `tools_blocks`, which keeps lists and the log."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from app.blocks import items, schedules
from app.blocks.kinds import KindError
from app.brain import device_words, lang, repeats, takeback
from app.brain import when as W
from app.brain.ctx import TurnCtx, refused
from app.brain.matching import match_key
from app.brain.tools_blocks import _minutes, _named, _names, _same
from app.utils.ltm_crypto import decrypt_field, encrypt_field
from app.utils.time import USER_TZ

# ── schedules ────────────────────────────────────────────────────────────────

# A time the tool could not read goes back to the model as what to do next, never a dead end.
_ASK_TIME = ("could not read the time: in_minutes is a whole number of minutes from now above 0 "
             "(«in half an hour» = 30), when is the user's own words («at 5», «بكرا الصبح»); a day counted "
             "from something of his («ليلة السفر», «قبل العيد») is yours to work out from what he told you, sent "
             "as YYYY-MM-DD HH:MM; if it is not known, ask the user when")
_ASK_REPEAT = ("could not read the repeat: daily|weekly|monthly|yearly, the user's own words with every "
               "day he said («كل اتنين واربعا»), or an RRULE")
RANG_WINDOW = timedelta(hours=2)
MESSAGE = "message_to_future_self"


def _anchor_time(row_id: str) -> Optional[Any]:
    """The time of an existing reminder or task, for «قبل الاجتماع بربع ساعة»."""
    row = schedules.get(row_id)
    if row and row.get("fire_at"):
        return W.aware_utc(row["fire_at"])
    item = items.get(row_id)
    return W.aware_utc(item["due"]) if item and item.get("due") else None


# A timed command left out by the model is read from his own words: off before on, so
# «طفّي المكيف» is never read as «شغّل».
_OFF = re.compile(r"(\bطف|\bاطف|\bسكر|\bوقف|\bturn(?:ed)? off\b|\bswitch off\b|\boff\b)")
_ON = re.compile(r"(\bشغل|\bولع|\bافتح|\bturn(?:ed)? on\b|\bswitch on\b|\bon\b)")


def _command_in(words: str) -> str:
    text = re.sub(r"[ًٌٍَُِّْـ]", "", str(words or "").lower())
    return "off" if _OFF.search(text) else "on" if _ON.search(text) else ""


def _device_timer(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """«طفّي المكيف بعد ساعة»: the device and the value, checked now, sent by the runner
    at the time (a `scene` row marked `asked`, so a scene does not cancel it). With no value,
    the command his words say (`_command_in`), never a guess."""
    from app.brain.tools_world import _resolve_device
    from app.features.device_store import command_payload

    asked = str(args.get("device") or "")
    takeback.tried_for_later(ctx, asked.strip().lower())
    device = _resolve_device(asked)
    if device is None:
        return refused("no device by that name")
    takeback.tried_for_later(ctx, device["name"])
    value = str(args.get("value") or args.get("action") or "").strip() or \
        _command_in(f"{args.get('text') or ''} {ctx.message}")
    res = command_payload(device, value, value)
    if not res.get("ok"):
        return refused("that device does not take this value", allowed=res.get("allowed"))
    label = device.get("label") or device["name"]
    return {"kind": "scene", "text": device_words.to_do(label, res),
            "payload": {"device": device["name"], "value": res["payload"], "asked": True}}


def schedule(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    out = _schedule(args, ctx)
    if args.get("device") and not out.get("ok") and not out.get("reply"):
        # A timed device command that was not set says so; the device is left alone this turn.
        out = {**out, "reply": lang.say("timer_failed", label=str(args.get("device")))}
    return out


def _schedule(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    kind, text = str(args.get("kind") or "reminder"), str(args.get("text") or "").strip()
    if kind == "task":
        return refused("a task is made with task_create, after the user's yes")
    if kind == "weekly_summary":
        return refused("the weekly summary is set with weekly_summary_set")
    if kind not in ("reminder", MESSAGE) and not args.get("device"):
        return refused("kind is reminder or message_to_future_self; a device's command needs `device`")
    if not text and not args.get("device"):
        return refused("text is empty: what to remind him of, in his words")
    payload = None
    if args.get("important") and kind == "reminder":
        # Through a Focus only when he asked for that, never by default.
        payload = {"important": True, **({"break_focus": True} if args.get("break_focus") else {})}
    if args.get("device"):
        timer = _device_timer(args, ctx)
        if not timer.get("kind"):
            return timer
        kind, text, payload = timer["kind"], timer["text"], timer["payload"]
    # The model gives minutes or the user's words; the clock arithmetic is ours.
    minutes = _minutes(args.get("in_minutes"))
    if args.get("in_minutes") not in (None, "") and (minutes is None or minutes < 0):
        return refused(_ASK_TIME, in_minutes=args.get("in_minutes"))
    if args.get("before_id"):
        anchor = _anchor_time(str(args["before_id"]))
        if anchor is None:
            return refused("no reminder or task with a time has that id")
        fire_at = anchor - timedelta(minutes=_minutes(args.get("before_minutes")) or 0)
        if fire_at <= W.now_utc():
            return refused("that time has already passed", when=W.local_text(fire_at))
    elif minutes is not None and minutes > 0:
        fire_at = W.now_utc() + timedelta(minutes=minutes)
    elif minutes == 0 or W.is_now(args.get("when")):
        fire_at = W.now_utc() + W.NOW_DELAY
    else:
        fire_at = W.parse_when(args.get("when"), waking=bool(W.WAKING.search(f"{ctx.message} {text}")),
                               every=bool(args.get("recurrence")))
    if fire_at is None:
        return refused(_ASK_TIME, when=args.get("when"))
    if fire_at > W.now_utc() + W.FAR:
        return refused("more than a year from now: ask him which date he means", when=W.local_text(fire_at))
    rule = repeats.recurrence_rule(args.get("recurrence"))
    if rule is None:
        return refused(_ASK_REPEAT)
    if rule and args.get("when"):
        fire_at = repeats.from_now(rule, fire_at, str(args["when"]))
    fire_at = repeats.starts(rule, fire_at)
    if fire_at is None:
        return refused("the repeat ends before its first time: ask him until when")
    # The same reminder twice in one turn is the model repeating itself, never two of them.
    same = (kind, text, fire_at.replace(second=0, microsecond=0), rule)
    before = ctx.scheduled.get(same)
    if before and (schedules.get(before["id"]) or {}).get("status") == "pending":
        return before
    kept = text
    if kind == MESSAGE:
        # Sealed at rest, and never read out before its time.
        kept = encrypt_field(text)
        payload = {"encrypted": kept != text}
    try:
        sid = schedules.add(kind, kept, fire_at, payload, recurrence=rule)
    except KindError as exc:
        return refused(str(exc))
    if not sid:
        return refused("not saved")
    if args.get("device"):
        takeback.set_for_later(ctx, payload["device"], payload["value"])
    phrase, every = "scheduled", repeats.said(rule)
    if kind in ("scene", MESSAGE):
        phrase = "scheduled_scene" if kind == "scene" else "scheduled_message"
    elif every:
        phrase = "scheduled_repeats"
    elif payload:
        phrase = "scheduled_alarm"
    ctx.scheduled[same] = {
        "ok": True, "id": sid, "when": W.local_text(fire_at), **({"recurrence": rule} if rule else {}),
        "reply": lang.say(phrase, text=text, time=W.said(fire_at), **({"repeat": every} if every else {}))}
    return ctx.scheduled[same]


def _device_timers() -> List[Dict[str, Any]]:
    """Timed device commands the user asked for: shown and cancellable like reminders."""
    return [s for s in schedules.list_schedules("scene", status="pending")
            if (s.get("payload") or {}).get("asked")]


def _rang_lately(row: Dict[str, Any]) -> bool:
    fired = row.get("fired_at")
    return bool(fired) and W.aware_utc(fired) >= W.now_utc() - RANG_WINDOW


def _skipped(row: Dict[str, Any]) -> Optional[Any]:
    """The occurrence after the next one, for «اليوم بس لا»; None when it does not repeat."""
    from app.services.schedule_runner import next_occurrence

    rule = str(row.get("recurrence") or "")
    if not rule:
        return None
    return next_occurrence(rule, schedules.series_anchor(row), W.aware_utc(row["fire_at"]))


def _reminders() -> List[Dict[str, Any]]:
    """Reminders and the device timers he asked for: the daily nudge and a scene's own reverts
    are not his to edit or cancel here."""
    return schedules.list_schedules("reminder", status="pending") + _device_timers()


_A_MESSAGE = re.compile(r"رسال|message|letter")


def picked_of(args: Dict[str, Any], pool: List[Dict[str, Any]], getter) -> Dict[str, Any]:
    """The rows he names among ``pool``, or his messages to himself, by «الرسالة» or by their own
    words; what one says is never repeated back, for it is sealed until its time."""
    said = match_key(str(args.get("match_text") or ""))
    sealed = schedules.list_schedules(MESSAGE, status="pending")
    shut = {r["id"]: {**r, "text": lang.say("message_to_self")} for r in sealed}
    picked = _named(args, pool, lambda i: getter(i) or shut.get(i))
    if "rows" in picked or picked.get("needs_choice") or not said:
        return picked
    opened = [{**r, "text": decrypt_field(r.get("text") or "")} for r in sealed]
    theirs = _named(args, opened, shut.get)
    rows = theirs.get("rows") or (list(shut.values()) if _A_MESSAGE.search(said) else [])
    if len(rows) == 1 or (rows and args.get("all_matching")):
        return {"rows": [shut[r["id"]] for r in rows]}
    if len(rows) > 1:
        return refused("ambiguous", needs_choice=True, candidates=[
            {"id": r["id"], "text": shut[r["id"]]["text"], "due": W.iso(r["fire_at"])} for r in rows[:8]])
    return picked


# A day of a repeat is let go by ringing the ones before it by themselves: more than this many and
# he is asked nearer the day.
_RINGS_BEFORE = 7
# A series that began, or begins within a week, is running: a new repeat of it is counted from now.
_RUNNING = timedelta(days=7)


def _without_day(row: Dict[str, Any], day: date, ctx: TurnCtx) -> Dict[str, Any]:
    """«هالأربعا ما في اجتماع» of a repeat: that day's ring alone goes. The rings before it are kept as
    rings of their own and the series goes on after it, for a phone repeats by the rule it holds and
    has no way to leave one day out."""
    at, before = W.aware_utc(row["fire_at"]), []
    while at is not None and at.astimezone(USER_TZ).date() < day and len(before) <= _RINGS_BEFORE:
        before.append(at)
        at = _skipped({**row, "fire_at": at})
    if len(before) > _RINGS_BEFORE:
        return refused("that day is too far ahead to let go now: tell him to ask again in its week")
    if at is None or at.astimezone(USER_TZ).date() != day:
        return refused("it does not ring on that day, so nothing was changed", next=W.local_text(at))
    after = _skipped({**row, "fire_at": at})
    if after is None:
        return refused("no ring is left after that day; cancel it instead")
    for ring in before:
        schedules.snooze(row, ring)
    schedules.update(row["id"], fire_at=after, keep_series=True)
    return {"ok": True, "changed": 1, "when": W.local_text(after), "still_rings": [W.local_text(b) for b in before],
            "reply": lang.say("ring_let_go", names=_names([row]), day=W.said_day(day), time=W.said((before or [after])[0]))}


def _this_time(row: Dict[str, Any], minutes: int, ctx: TurnCtx) -> Optional[Any]:
    """«أجّليه عشر دقايق» of a repeat that has not rung yet: this ring moves, as a copy of its own,
    and the series goes on from the one after at its own hour. The time it rings; None when no ring
    is left after this one, and the row itself is moved."""
    after = _skipped(row)
    if after is None:
        return None
    at = W.aware_utc(row["fire_at"]) + timedelta(minutes=minutes)
    copy = schedules.snooze(row, at)
    schedules.update(row["id"], fire_at=after, keep_series=True)
    if copy:
        ctx.artifacts.setdefault("moved_once", {})[row["id"]] = copy
    return at


def _series_from(row: Dict[str, Any], every: str, at: Any, words: str) -> Any:
    """Where a changed repeat is counted from (`repeats.from_now`): a running series from now, not
    from the next ring it had, or a day he just put in («الاتنين والأربعا» for «الأحد والأربعا») is
    left out for a week. One that is to begin later begins then."""
    if not row.get("recurrence") or W.aware_utc(schedules.series_anchor(row)) > W.now_utc() + _RUNNING:
        return at
    return repeats.from_now(every, at, words)


def schedule_update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    pool = _reminders()
    known = {r["id"] for r in pool}
    # Just rang: a one-time reminder is no longer pending, but «أجّليه» still means it.
    pool += [r for r in schedules.list_schedules("reminder", fired_since=W.now_utc() - RANG_WINDOW)
             if r["id"] not in known and r.get("status") == "sent"]
    def getter(i):
        return next((r for r in pool if r["id"] == i), None)

    picked = picked_of(args, pool, getter)
    if "rows" not in picked:
        return picked
    rows = picked["rows"]
    rule: Optional[str] = None
    if args.get("stop_repeat"):
        rule = ""
    elif args.get("recurrence"):
        rule = repeats.recurrence_rule(args["recurrence"])
        if not rule:
            return refused(_ASK_REPEAT)
    if args.get("text") is not None and not str(args["text"]).strip():
        args = {k: v for k, v in args.items() if k != "text"}
    shift = _minutes(args.get("shift_minutes"))
    fire_at: Optional[Any] = None
    if args.get("when") and not shift:
        fire_at = W.parse_when(args["when"], waking=bool(W.WAKING.search(ctx.message)))
        if fire_at is None:
            return refused("could not read the time; pass shift_minutes or the user's words",
                           when=args["when"])
    if args.get("skip_day"):
        day = W.parse_day(args["skip_day"])
        if day is None or len(rows) != 1 or not rows[0].get("recurrence"):
            return refused("skip_day is one day of one reminder that repeats: his words («الأربعا») or YYYY-MM-DD")
        return _without_day(rows[0], day, ctx)
    now = W.now_utc()
    if shift and any(W.aware_utc(r["fire_at"]) + timedelta(minutes=shift) <= now
                     for r in rows if not _rang_lately(r) and W.aware_utc(r["fire_at"]) > now):
        # Brought forward past now it would never ring.
        return refused("that time has already passed", reply=lang.say("time_gone"))
    moved = None
    before = [schedules.get(r["id"]) for r in rows]
    for r in rows:
        at, once = fire_at, False
        if args.get("skip_next"):
            at = _skipped(r)
            if at is None:
                return refused("it does not repeat; cancel it instead")
        elif shift:
            if _rang_lately(r):
                # Just rang: snooze this ring (a repeat's series stays as it is), as the
                # notification's «later» does.
                schedules.snooze(r, W.now_utc() + timedelta(minutes=shift))
                moved = W.now_utc() + timedelta(minutes=shift)
                continue
            if r.get("recurrence") and rule is None and args.get("every_time") is not True:
                moved = _this_time(r, shift, ctx)
                once = moved is not None
            # From its own time, not from now: «أجّليه كمان نص ساعة» adds to what is set.
            at = None if once else max(W.aware_utc(r["fire_at"]), now) + timedelta(minutes=shift)
        every = rule if rule is not None else str(r.get("recurrence") or "")
        if every and not args.get("skip_next") and (at or rule):
            # The row's next time is one its repeat rings on.
            at = at or W.aware_utc(r["fire_at"])
            if rule:
                at = _series_from(r, every, at, str(args.get("when") or "") if fire_at else "")
            at = repeats.starts(every, at) or at
            # The turn moved this ring alone first, and now all of them: the one alone goes.
            alone = ctx.artifacts.get("moved_once", {}).pop(r["id"], None)
            if alone:
                schedules.delete(alone)
        status = "pending" if r.get("status") == "sent" and at else None
        payload = None
        flags = {k: args[k] for k in ("important", "break_focus") if isinstance(args.get(k), bool)}
        if flags and r.get("kind") == "reminder":
            payload = {**(r.get("payload") or {}), **flags}
        text = args.get("text")
        if text is not None and (r.get("payload") or {}).get("encrypted"):
            text = encrypt_field(str(text).strip())
        schedules.update(r["id"], text=text, fire_at=at, recurrence=rule, status=status,
                         payload=payload, keep_series=bool(args.get("skip_next")))
        moved = at or moved
    if _same([b for b in before if b], schedules.get) and not moved:
        return refused("nothing changed", reply=lang.say("nothing_changed"))
    phrase = "edited" if moved is None else "moved_once" if once and len(rows) == 1 else "edited_to"
    return {"ok": True, "changed": len(rows), "when": W.local_text(moved) if moved else None,
            "reply": lang.say(phrase, names=_names(rows), time=W.said(moved))}

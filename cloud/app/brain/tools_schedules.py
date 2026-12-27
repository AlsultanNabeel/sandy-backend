"""Her tools for reminders and timers: `schedule` (a reminder, a message to his future self, a
device on a timer) and `schedule_update`. Split from `tools_blocks`, which keeps lists and the log."""

from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Dict, List, Optional

from app.blocks import items, schedules
from app.blocks.kinds import KindError
from app.brain import device_words, lang, takeback
from app.brain import when as W
from app.brain.ctx import TurnCtx, refused
from app.brain.tools_blocks import _minutes, _named, _names, _same

# ── schedules ────────────────────────────────────────────────────────────────

# A time the tool could not read goes back to the model as what to do next, never a dead end.
_ASK_TIME = ("could not read the time: in_minutes is a whole number of minutes from now above 0 "
             "(«in half an hour» = 30), when is the user's own words («at 5», «بكرا الصبح»); if "
             "neither is clear, ask the user when")
RANG_WINDOW = timedelta(hours=2)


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
        fire_at = W.parse_when(args.get("when"))
    if fire_at is None:
        return refused(_ASK_TIME, when=args.get("when"))
    rule = W.recurrence_rule(args.get("recurrence"))
    if rule is None:
        return refused("recurrence must be daily|weekly|monthly|yearly or an RRULE")
    # The same reminder twice in one turn is the model repeating itself, never two of them.
    same = (kind, text, fire_at.replace(second=0, microsecond=0), rule)
    before = ctx.scheduled.get(same)
    if before and (schedules.get(before["id"]) or {}).get("status") == "pending":
        return before
    try:
        sid = schedules.add(kind, text, fire_at, payload, recurrence=rule)
    except KindError as exc:
        return refused(str(exc))
    if not sid:
        return refused("not saved")
    if args.get("device"):
        takeback.set_for_later(ctx, payload["device"], payload["value"])
    said = "scheduled_scene" if kind == "scene" else "scheduled_alarm" if payload else "scheduled"
    ctx.scheduled[same] = {"ok": True, "id": sid, "when": W.local_text(fire_at),
                           "reply": lang.say(said, text=text, time=W.local_text(fire_at))}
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
    """Reminders and the device timers he asked for: the daily nudge, a scene's own reverts
    and sealed messages are not his to edit or cancel here."""
    return schedules.list_schedules("reminder", status="pending") + _device_timers()


def schedule_update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    pool = _reminders()
    known = {r["id"] for r in pool}
    # Just rang: a one-time reminder is no longer pending, but «أجّليه» still means it.
    pool += [r for r in schedules.list_schedules("reminder", fired_since=W.now_utc() - RANG_WINDOW)
             if r["id"] not in known and r.get("status") == "sent"]
    def getter(i):
        return next((r for r in pool if r["id"] == i), None)

    picked = _named(args, pool, getter)
    if "rows" not in picked:
        return picked
    rows = picked["rows"]
    rule: Optional[str] = None
    if args.get("stop_repeat"):
        rule = ""
    elif args.get("recurrence"):
        rule = W.recurrence_rule(args["recurrence"])
        if not rule:
            return refused("recurrence must be daily|weekly|monthly|yearly or an RRULE")
    shift = _minutes(args.get("shift_minutes"))
    fire_at: Optional[Any] = None
    if args.get("when") and not shift:
        fire_at = W.parse_when(args["when"])
        if fire_at is None:
            return refused("could not read the time; pass shift_minutes or the user's words",
                           when=args["when"])
    moved = None
    before = [schedules.get(r["id"]) for r in rows]
    for r in rows:
        at = fire_at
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
            # From its own time, not from now: «أجّليه كمان نص ساعة» adds to what is set.
            base = max(W.aware_utc(r["fire_at"]), W.now_utc())
            at = base + timedelta(minutes=shift)
        status = "pending" if r.get("status") == "sent" and at else None
        payload = None
        flags = {k: args[k] for k in ("important", "break_focus") if isinstance(args.get(k), bool)}
        if flags and r.get("kind") == "reminder":
            payload = {**(r.get("payload") or {}), **flags}
        schedules.update(r["id"], text=args.get("text"), fire_at=at, recurrence=rule, status=status,
                         payload=payload, keep_series=bool(args.get("skip_next")))
        moved = at or moved
    if _same([b for b in before if b], schedules.get) and not moved:
        return refused("nothing changed", reply=lang.say("nothing_changed"))
    reply = (lang.say("edited_to", names=_names(rows), time=W.local_text(moved)) if moved
             else lang.say("edited", names=_names(rows)))
    return {"ok": True, "changed": len(rows), "when": W.local_text(moved) if moved else None,
            "reply": reply}

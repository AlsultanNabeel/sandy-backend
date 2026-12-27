"""`focus`: start, stop, read or total his focus (pomodoro) session from the chat and the call, the
robot's call included. It is the app's own session (`features/focus_store`): one per account, the
same ring on the robot, the same phases on the minute runner, the same quiet for alerts and
suggestions while it runs. Before 16 Dec 2026 only the app's focus screen could start one, and
she could neither start, stop nor tell it.

No question first: a session pays, sends and deletes nothing, and a stop is one word away. A stop
from talk is a cancel (`stop_focus(completed=False)`): he is stopping before its time, so only
the minutes he did count and no end scene runs. A session that ends by itself still ends as done.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.brain.when import PERIODS, period_range
from app.features import focus_store

_I = {"type": "integer"}

ACTIONS = ("start", "stop", "status", "history")

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "focus",
     "description": ("جلسة تركيز (بومودورو)، نفسها اللي بصفحة التركيز وعلى الروبوت: start «بدي أركّز ساعة»، "
                     "«ابدئي تركيز 25 دقيقة»؛ stop «وقّفي التركيز»؛ status «قديش ضايل؟»؛ history «قديش ركّزت هالأسبوع؟»، "
                     "«how much did I focus this month» (period؛ مش recall). ابدئي فوراً بلا سؤال، 25 دقيقة لو ما حكى. Start, stop, read or total "
                     "his focus sessions; start at once."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(ACTIONS)},
         "minutes": {**_I, "description": "دقايق التركيز بكل جولة (1 لـ 240)"},
         "break_minutes": {**_I, "description": "دقايق الاستراحة بين الجولات (اختياري)"},
         "rounds": {**_I, "description": "قديش جولة (1 لـ 12)"},
         "label": {"type": "string", "description": "على شو بيركّز، بكلامه (اختياري)"},
         "period": {"type": "string", "enum": list(PERIODS), "description": "مع history: الفترة، week لو ما حكى"}},
         "required": ["action"]}},
]


def _state(s: Dict[str, Any]) -> Dict[str, Any]:
    """What she tells of a running session: its phase, round and what is left, as numbers."""
    return {"phase": s["phase"], "round": s["cycle_idx"], "rounds": s["cycles"],
            "focus_minutes": s["focus_min"], "break_minutes": s["break_min"],
            "remaining_minutes": s["remaining_min"], "remaining_seconds": s["remaining_sec"],
            "label": s["label"]}


def focus(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    action = str(args.get("action") or "").strip()
    if action == "status":
        s = focus_store.focus_status()
        return {"ok": True, "active": False} if not s.get("active") else {
            "ok": True, "active": True, **_state(s)}
    if action == "history":
        return _history(str(args.get("period") or "week"))
    if action == "stop":
        r = focus_store.stop_focus(completed=False)
        if not r.get("ok"):
            return refused("no_session", reply=lang.say("focus_none"))
        return {"ok": True, "stopped": True, "minutes": r["minutes"], "label": r["label"]}
    if action != "start":
        return refused(f"unknown action {action!r}")
    r = focus_store.start_focus(focus_min=_number(args.get("minutes"), 25),
                                break_min=_number(args.get("break_minutes"), 0),
                                cycles=_number(args.get("rounds"), 1),
                                label=str(args.get("label") or ""))
    if not r.get("ok"):
        if r.get("error") == "already_active":
            return refused("already_active", reply=lang.say("focus_already"),
                           **_state(focus_store.focus_status()))
        return refused(r.get("error") or "not started", **({"reply": r["message"]} if r.get("message") else {}))
    return {"ok": True, "started": True, "minutes": r["focus_min"],
            "break_minutes": r["break_min"], "rounds": r["cycles"], "label": r["label"]}


def _history(period: str) -> Dict[str, Any]:
    """His finished sessions of a period (`focus_store.focus_between`): the minutes in all of
    them and the newest few, each with its day. A running session is told by `status`."""
    if period not in PERIODS:
        period = "week"
    start, end = period_range(period)
    h = focus_store.focus_between(start, end)
    return {"ok": True, "period": period, "minutes": h["minutes"], "sessions": h["count"],
            "newest": [{"label": r["label"], "minutes": r["minutes"], "finished": r["completed"],
                        "started_at": r["started_at"]} for r in h["sessions"]]}


def _number(value: Any, default: int) -> int:
    """The model's number, which the live model sometimes sends as a float or a string."""
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


HANDLERS = {"focus": focus}

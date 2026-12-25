"""`robot_events`: what happened on his robot, from the chat and the call, the robot's call
included («ليش وقف الراديو؟»، «ليش طفيتي؟»). The rows are the robot's own history
(`features/robot_events.py`): every wake, call and radio open and close with its reason, every
start with why the board restarted, crashes, and Wi-Fi and server drops, kept thirty days.

Read only, his own scope only, newest first, one short page so the reply stays small. The rows
hold only short words the board and the server chose, never anything a person typed.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.brain.ctx import TurnCtx, refused
from app.brain.when import local_text
from app.features import robot_events as RE
from app.utils.time_awareness import parse_ts

PAGE = 20

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "robot_events",
     "description": ("سجل شو صار عالروبوت آخر 30 يوم: «ليش وقف الراديو؟»، «ليش طفيتي/عدتي التشغيل؟»، «انقطع "
                     "الواي فاي؟». الأحدث أول. boot=تشغيل وسبب الإعادة (panic، watchdog، brownout، update...)، "
                     "crash=ملخص الانهيار، radio/call=فتح وسكّر مع السبب، wake=كلمة التنبيه، "
                     "update=تحديث ما زبط، wifi=انقطاع ورجوع. قوليله السبب بكلمات بسيطة. Read what happened on his robot, newest first."),
     "parameters": {"type": "object", "properties": {
         "days": {"type": "integer", "description": "كم يوم لورا، 1 لـ 30 (افتراضي 2)"},
         "kind": {"type": "string", "enum": sorted(RE.KINDS)}}}},
]


def robot_events(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    kind = str(args.get("kind") or "").strip()
    if kind and kind not in RE.KINDS:
        return refused(f"unknown kind {kind!r}")
    try:
        days = int(args.get("days") or 2)
    except (TypeError, ValueError):
        days = 2
    rows = RE.recent(days=days, kind=kind, limit=500)
    # Each on his clock: «restarted at 23:10» was said two hours early.
    page = [{**r, "at": local_text(parse_ts(r["at"]))} for r in rows[:PAGE]]
    return {"ok": True, "events": page, "more": max(0, len(rows) - PAGE)}


HANDLERS = {"robot_events": robot_events}

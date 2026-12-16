"""Her face between tasks, as brain tools (`features/idle_life`): `coming_home` lets her know he
is on his way home, so her face looks at the door while he comes and greets him when he is back,
or that he is home now, or that he is not coming after all; `birthday_set` keeps his birthday so
her face celebrates it. With the ``idle_life`` switch on, in the chat and on the call
(`tools._switched`).

No question first: nothing leaves his account, and only her own face changes.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.features import idle_life

# How far ahead «I'll be home in …» may be.
MINUTES_MAX = 12 * 60

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "coming_home",
     "description": ("لما يقول إنه بالطريق عالبيت («أنا جاي»، «بوصل بعد نص ساعة») state=on_way مع minutes إذا "
                     "قال قديش؛ لما يقول إنه وصل («وصلت») state=arrived؛ لما يقول إنه مش جاي state=cancel. "
                     "وجهك عالروبوت بيستناه وبيرحّب فيه. Only his own way home, never someone else's."),
     "parameters": {"type": "object", "properties": {
         "state": {"type": "string", "enum": ["on_way", "arrived", "cancel"]},
         "minutes": {"type": "integer", "description": f"مع on_way: بعد قديش دقيقة بيوصل، من 1 لـ {MINUTES_MAX}"}},
         "required": ["state"]}},
    {"name": "birthday_set",
     "description": ("لما يقلك عيد ميلاده هو («عيد ميلادي ٣ أيار») month و day؛ لما يطلب تنسيه clear=true. "
                     "وجهك عالروبوت بيحتفل فيه. Only his own birthday; someone else's goes to person_note."),
     "parameters": {"type": "object", "properties": {
         "month": {"type": "integer", "description": "من 1 لـ 12"},
         "day": {"type": "integer", "description": "من 1 لـ 31"},
         "clear": {"type": "boolean"}},
         "required": []}},
]


def offered(user_id: str) -> bool:
    return idle_life.offered(user_id)


def coming_home(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("off")
    state = str(args.get("state") or "")
    if state == "on_way":
        minutes = args.get("minutes")
        try:
            minutes = int(minutes) if minutes not in (None, "") else None
        except (TypeError, ValueError):
            return refused("bad_minutes")
        if minutes is not None and not 1 <= minutes <= MINUTES_MAX:
            return refused("bad_minutes")
        idle_life.coming(minutes)
        return {"ok": True, "state": state, "reply": lang.say("idle_coming_on")}
    if state == "arrived":
        sent = idle_life.welcome(ctx.user_id)
        return {"ok": True, "state": state, "welcomed": bool(sent), "reply": ""}
    if state == "cancel":
        idle_life.not_coming()
        return {"ok": True, "state": state, "reply": lang.say("idle_coming_off")}
    return refused("bad_state")


def birthday_set(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("off")
    if args.get("clear"):
        idle_life.forget_birthday()
        return {"ok": True, "cleared": True, "reply": lang.say("idle_birthday_gone")}
    try:
        month, day = int(args.get("month")), int(args.get("day"))
        date(2024, month, day)   # a leap year, so 29 February is a real day
    except (TypeError, ValueError):
        return refused("bad_date")
    idle_life.set_birthday(month, day)
    return {"ok": True, "month": month, "day": day,
            "reply": lang.say("idle_birthday_kept", day=lang.number(day),
                              month=lang.MONTHS[lang.current()][month - 1])}


HANDLERS = {"coming_home": coming_home, "birthday_set": birthday_set}

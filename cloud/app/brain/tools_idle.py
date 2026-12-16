"""Her face between tasks, as a brain tool (`features/idle_life`): `coming_home` lets her know he
is on his way home, so her face looks at the door while he comes and greets him when he is back,
or that he is home now, or that he is not coming after all. With the ``idle_life`` switch on, in
the chat and on the call (`tools._switched`).

No question first: nothing leaves his account, and only her own face changes.
"""
from __future__ import annotations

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


HANDLERS = {"coming_home": coming_home}

"""`settings`: her dialect and his monthly spending limit, from the chat and the call, the
robot's call included (20 Dec 2026). Before, only the app's Persona screen (`/api/persona`) and
My Life's budget field (`/api/budget`) changed them.

The Persona screen's free text stays his to type: standing instructions from talk are rules,
which he agrees to (`tools_learning`). The skills' permission to turn on by themselves stays on
the Skills screen: `skill_store.set_auto` refuses any tool by design.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.brain.persona import DIALECT_PRESETS
from app.features import users_store

ACTIONS = ("status", "set")

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "settings",
     "description": ("إعدادات ساندي، نفسها اللي بالتطبيق: status «شو لهجتك؟»، «قديش ميزانيتي؟»؛ set dialect "
                     "«احكي مصري»، budget حد المصروف بالشهر «حطّلي ميزانية 3000 بالشهر» (0 بيشيلها). غيّري "
                     "فوراً بلا سؤال. Read or change her dialect and his monthly spending limit."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(ACTIONS)},
         "dialect": {"type": "string", "enum": sorted(DIALECT_PRESETS)},
         "budget": {"type": "number", "description": "حد المصروف بالشهر، 0 بيشيله"}},
         "required": ["action"]}},
]


def _status(user_id: str) -> Dict[str, Any]:
    return {"dialect": users_store.get_persona(user_id)["dialect"],
            "budget": users_store.get_budget(user_id)}


def settings(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    action = str(args.get("action") or "").strip()
    uid = ctx.user_id
    if action == "status":
        return {"ok": True, **_status(uid)}
    if action != "set":
        return refused(f"unknown action {action!r}")
    dialect, budget = args.get("dialect"), args.get("budget")
    if dialect is None and budget is None:
        return refused("nothing_to_change", reply=lang.say("notify_nothing"))
    if dialect is not None and dialect not in DIALECT_PRESETS:
        names = lang.say("sep").join(p["label"] for p in DIALECT_PRESETS.values())
        return refused("bad_dialect", reply=lang.say("settings_bad_dialect", names=names))
    if budget is not None and (isinstance(budget, bool) or not isinstance(budget, (int, float))
                               or budget < 0):
        return refused("bad_amount", reply=lang.say("settings_bad_budget"))
    if dialect is not None and not users_store.set_persona(uid, dialect=dialect):
        return refused("not_saved", reply=lang.say("ir_not_saved"))
    if budget is not None and not users_store.set_budget(uid, float(budget)):
        return refused("not_saved", reply=lang.say("ir_not_saved"))
    return {"ok": True, **_status(uid)}


HANDLERS = {"settings": settings}

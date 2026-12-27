"""`settings`: her dialect, his monthly spending limit, his currency, which model writes his chat replies, how
long her replies are and his «reply on the robot» switch, from
the chat and the call, the robot's call included (20 Dec 2026). Before, only the app's Persona
screen (`/api/persona`) and My Life's budget field (`/api/budget`) changed the first two; the
switch is also the chat's and the call's button (`/api/robot-voice`, `features/robot_voice`).

The Persona screen's free text stays his to type: standing instructions from talk are rules,
which he agrees to (`tools_learning`). The skills' permission to turn on by themselves stays on
the Skills screen: `skill_store.set_auto` refuses any tool by design.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.brain.currency import name as currency_name
from app.brain.persona import DIALECT_PRESETS, dialect_line
from app.brain.reply_length import rule as length_rule
from app.features import money, robot_voice, users_store

ACTIONS = ("status", "set")

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "settings",
     "description": ("إعدادات ساندي، نفسها اللي بالتطبيق: status «شو لهجتك؟»، «قديش ميزانيتي؟»؛ set dialect "
                     "«احكي مصري»، budget حد المصروف بالشهر «حطّلي ميزانية 3000 بالشهر» (0 بيشيلها)، currency عملته الدائمة لمصاريفه «عملتي الشيكل»، "
                     "reply_on_robot ردودك بالشات والمكالمة بتطلع من سماعة الروبوت «خلي الروبوت يرد» true، "
                     "«رجعي ردي عالجوال» false. reply_model أي موديل بيكتب ردود الشات: «جاوبيني دايماً بالموديل الكبير/الأذكى» big، «رجعيه تلقائي/أسرع» auto (المكالمة إلها موديلها)، "
                     "reply_length طول ردودك دايماً: «خلي ردودك أطول» long، «اختصري دايماً» short، «وسط» normal، «على قد السؤال» auto؛ «اختصري» لجواب واحد مش إعداد. "
                     "غيّري فوراً بلا سؤال. Read or change her dialect, his monthly "
                     "spending limit, the currency his spending is counted in, which model writes chat replies, how long her replies always are, and whether her replies are spoken by the robot."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(ACTIONS)},
         "dialect": {"type": "string", "enum": sorted(DIALECT_PRESETS)},
         "budget": {"type": "number", "description": "حد المصروف بالشهر، 0 بيشيله"},
         "currency": {"type": "string", "description": "ISO (ILS, JOD, USD...)؛ none بتشيلها. اللي اندفع بيضل زي ما هو وقيمته بتنحسب بالجديدة"},
         "reply_model": {"type": "string", "enum": list(users_store.REPLY_MODELS),
                         "description": "auto: الخفيف للحكي والكبير للأدوات؛ big: الكبير دايماً"},
         "reply_length": {"type": "string", "enum": list(users_store.REPLY_LENGTHS)},
         "reply_on_robot": {"type": "boolean",
                            "description": "true: الرد بيطلع من الروبوت بصوتها؛ false: من الجوال"}},
         "required": ["action"]}},
]


def _status(user_id: str) -> Dict[str, Any]:
    persona = users_store.get_persona(user_id)
    return {"dialect": persona["dialect"], "reply_model": persona["reply_model"],
            "reply_length": persona["reply_length"],
            "budget": users_store.get_budget(user_id), "currency": users_store.get_currency(user_id),
            "reply_on_robot": users_store.reply_on_robot(user_id)}


def settings(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    action = str(args.get("action") or "").strip()
    uid = ctx.user_id
    if action == "status":
        return {"ok": True, **_status(uid)}
    if action != "set":
        return refused(f"unknown action {action!r}")
    dialect, budget, on_robot = args.get("dialect"), args.get("budget"), args.get("reply_on_robot")
    reply_model = args.get("reply_model")
    reply_length = args.get("reply_length")
    currency = args.get("currency")
    if not str(currency or "").strip():
        currency = None         # an empty one is a field left empty, not «none»
    if all(v is None for v in (dialect, budget, currency, on_robot, reply_model, reply_length)):
        return refused("nothing_to_change", reply=lang.say("notify_nothing"))
    if on_robot is not None and not isinstance(on_robot, bool):
        return refused("bad_switch")
    if reply_model is not None and reply_model not in users_store.REPLY_MODELS:
        return refused("bad_reply_model")
    if reply_length is not None and reply_length not in users_store.REPLY_LENGTHS:
        return refused("bad_reply_length")
    if dialect is not None and dialect not in DIALECT_PRESETS:
        names = lang.say("sep").join(p["label"] for p in DIALECT_PRESETS.values())
        return refused("bad_dialect", reply=lang.say("settings_bad_dialect", names=names))
    if budget is not None and (isinstance(budget, bool) or not isinstance(budget, (int, float))
                               or budget < 0):
        return refused("bad_amount", reply=lang.say("settings_bad_budget"))
    if currency is not None:
        currency = str(currency).strip().upper()
        currency = "" if currency == "NONE" else currency
        if not users_store.is_currency(currency):
            return refused("bad_currency", reply=lang.say("settings_bad_currency"))
    if (dialect or reply_model or reply_length) and not users_store.set_persona(
            uid, dialect=dialect, reply_model=reply_model, reply_length=reply_length):
        return refused("not_saved", reply=lang.say("ir_not_saved"))
    if budget is not None and not users_store.set_budget(uid, float(budget)):
        return refused("not_saved", reply=lang.say("ir_not_saved"))
    had = users_store.get_currency(uid)
    if currency is not None and not money.choose(uid, currency):
        return refused("not_saved", reply=lang.say("ir_not_saved"))
    if on_robot is not None and not robot_voice.set_wanted(uid, on_robot):
        return refused("not_saved", reply=lang.say("ir_not_saved"))
    out = {"ok": True, **_status(uid)}
    if currency and currency != had:
        limit = users_store.get_budget(uid)
        out["reply"] = lang.say("money_changed" if had else "money_kept", currency=currency_name(currency))
        if had and limit:
            out["reply"] += " " + lang.say("money_check_budget", amount=lang.number(f"{limit:g}"))
    # This turn's prompt, and a whole call's, was built before the change: from now on, this.
    changed = [*([dialect_line(uid)] if dialect else []), *([length_rule(uid)] if reply_length else [])]
    if changed:
        out["rule"] = "\n".join(changed)
    if on_robot:
        # On with no robot that can speak now: she says so, and replies stay on the phone.
        node_id, why = robot_voice.robot(uid)
        if node_id is None:
            out["robot_not_ready"] = why
            out["reply"] = lang.say(f"robot_voice_{why}")
    return out


HANDLERS = {"settings": settings}

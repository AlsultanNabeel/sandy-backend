"""`self_state`: she answers about herself from her live state, in the chat and on the call, the
robot's call included («شو قطعك؟»، «مايكك شغال؟»، «شو بتقدري تعملي؟»، «زبط اللي طلبته؟»).

Before it she answered such a question from the model's own idea of an assistant. What is read
and what each state means is `features/self_state.py`; nothing about her is written here, so a
part or a tool added later is in the answer with no change to this file.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.blocks import events
from app.brain.ctx import TurnCtx, refused
from app.features import self_state as S

ABOUT = ("overview", "parts", "abilities", "actions")
# The last things she did: a few beside the rest, more when he asks about them.
ACTIONS_BRIEF, ACTIONS_FULL = 3, 12

SCHEMAS: List[Dict[str, Any]] = [
    {"name": S.TOOL,
     "description": (
         "حالتك إنتِ هلّق: أي سؤال عنك («شو قطعك؟»، «مايكك شغال؟»، «شو بتقدري تعملي؟»، «زبط اللي طلبته؟ "
         "ليش لأ؟»، «في إشي خربان عندك؟») جوابه من هون، مش من راسك. overview كل شي باختصار، parts قطع "
         "الروبوت، abilities كل قدراتك، actions آخر شي عملتيه وليش ما زبط. احكي بكلام بسيط عاللي سأل عنه "
         "بس، والمطفي أو الخربان قوليه بصراحة. unknown=ما بتعرفي، unchecked=القطعة موجودة وما في طريقة "
         "تفحصيها، unreachable=الروبوت مش متصل، off=مطفي لحسابه، wait_for_new_month=رصيد الشهر خلص وبيرجع أول الشهر، "
         "connected=خدماته الموصولة: لا تقولي عن المطفي أو الناطر إنه شغّال. Your own live "
         "state: channels, parts, abilities, what you did and why it failed. Never call unknown or "
         "unchecked working."),
     "parameters": {"type": "object", "properties": {
         "about": {"type": "string", "enum": list(ABOUT)}}}},
]


def _talking_on(ctx: TurnCtx) -> str:
    if ctx.source != "voice":
        return "chat"
    return "robot_call" if events.current_source() == "robot" else "app_call"


def self_state(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    about = str(args.get("about") or "overview").strip()
    if about not in ABOUT:
        return refused(f"unknown about {about!r}")
    if about == "abilities":
        runs = S.did(ctx.user_id)
        return {"ok": True, **S.abilities(ctx.user_id), "services": S.services(runs), "connected": S.connected(),
                "last_try_failed": S.last_failed(runs)}
    if about == "actions":
        runs = S.did(ctx.user_id)
        return {"ok": True, "actions": S.actions(runs, ACTIONS_FULL), "did": S.worked(runs, ACTIONS_FULL)}
    node = S.robot()
    out: Dict[str, Any] = {"ok": True}
    if about == "overview":
        out.update(talking_on=_talking_on(ctx), channels=S.channels(ctx.user_id, node))
    if isinstance(node, dict):
        out.update(robot=S.robot_state(node), parts=S.parts(node))
    else:
        out["robot"] = {"state": S.UNKNOWN if node == S.UNKNOWN else "not_paired"}
    if about == "parts":
        return out
    can, runs = S.abilities(ctx.user_id), S.did(ctx.user_id)
    if "wait_for_new_month" in can:
        out["wait_for_new_month"] = can["wait_for_new_month"]
    out.update(abilities_on={group: len(names) for group, names in can["on"].items()},
               abilities_off=can["off"], services=S.services(runs), connected=S.connected(),
               last_try_failed=S.last_failed(runs), last_actions=S.actions(runs, ACTIONS_BRIEF),
               did=S.worked(runs, ACTIONS_BRIEF))
    return out


HANDLERS = {S.TOOL: self_state}

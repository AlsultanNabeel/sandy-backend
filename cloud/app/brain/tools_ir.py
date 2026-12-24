"""`ir_remote`: teach, list and forget a remote's buttons from the chat and the call, the robot's
call included (20 Dec 2026). Before, only the app's device sheet could learn a button.

`learn` arms his robot's receiver for the button he names and answers at once: he presses the
remote after she has spoken, and the server saves the code it catches inside the window under
that button (`features/ir_learn`). Her face says which button she waits for, then «saved». A
learned button is pressed with `device_control` like any other (action = the button's name).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.brain import lang
from app.brain.ctx import TurnCtx, needs_confirmation, refused
from app.features import ir_learn

_S = {"type": "string"}
ACTIONS = ("learn", "buttons", "forget")

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "ir_remote",
     "description": ("أزرار الريموت (أشعة تحت الحمراء) اللي بتتحكّم فيها ساندي: learn لما يطلب تتعلّمي زر "
                     "(«علّمي زر تشغيل المروحة»، «احفظي زر الصوت»): الروبوت بيستنى وهو بيضغط الزر بعد ما "
                     "تحكي، فقوليله يوجّه الريموت عالروبوت ويضغط هلّق؛ buttons «شو الأزرار اللي بتعرفيها؟»، "
                     "«زبط؟»؛ forget «امسحي زر تشغيل». الزر المحفوظ بينضغط بـ device_control (action = "
                     "اسمه). Learn, list or forget a remote control button."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(ACTIONS)},
         "button": {**_S, "description": "اسم الزر بكلامه («تشغيل»، «off»)"},
         "device": {**_S, "description": "اسم جهاز الريموت إذا عنده أكتر من واحد"}},
         "required": ["action"]}},
]


def _remote(args: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    """(his remote, None) or (None, the refusal): the one named, or his only one."""
    from app.brain.tools_world import _resolve_device
    remotes = ir_learn.ir_devices()
    said = str(args.get("device") or "").strip()
    if said:
        d = _resolve_device(said)
        if d and d.get("control_type") == "ir":
            return d, None
        names = lang.say("sep").join(r.get("label") or r["name"] for r in remotes) or "—"
        return None, refused("not_found", reply=lang.say("ir_no_such_remote", said=said, names=names))
    if not remotes:
        return None, refused("no_remote", reply=lang.say("ir_no_remote"))
    if len(remotes) > 1:
        names = lang.say("sep").join(r.get("label") or r["name"] for r in remotes)
        return None, refused("which_remote", reply=lang.say("ir_which_remote", names=names))
    return remotes[0], None


def _learned(device: Dict[str, Any]) -> Dict[str, str]:
    return dict((device.get("meta") or {}).get("buttons") or {})


def ir_remote(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    action = str(args.get("action") or "").strip()
    if action not in ACTIONS:
        return refused(f"unknown action {action!r}")
    button = " ".join(str(args.get("button") or "").split()).lower()
    if action in ("learn", "forget") and not button:
        return refused("bad_button", reply=lang.say("ir_which_button"))
    device, no = _remote(args)
    if no:
        return no
    label = device.get("label") or device["name"]
    if action == "buttons":
        names = sorted(_learned(device))
        return {"ok": True, "device": label, "buttons": names,
                "reply": (lang.say("ir_buttons", label=label, names=lang.say("sep").join(names))
                          if names else lang.say("ir_no_buttons", label=label))}
    if action == "forget":
        from app.features.device_store import update_device
        learned = _learned(device)
        if button not in learned:
            return refused("not_learned", reply=lang.say("ir_not_learned", button=button, label=label))
        if not ctx.confirmed:
            return needs_confirmation(lang.say("ir_held_forget", button=button, label=label))
        learned.pop(button)
        r = update_device(device["name"], meta={**(device.get("meta") or {}), "buttons": learned})
        if not r.get("ok"):
            return refused(r.get("error", "not_saved"), reply=lang.say("ir_not_saved"))
        return {"ok": True, "forgot": button, "reply": lang.say("ir_forgot", button=button, label=label)}
    r = ir_learn.start(device, button, ctx.user_id)
    if not r.get("ok"):
        key = "ir_not_reached" if r.get("error") == "not_sent" else "ir_not_saved"
        return refused(r.get("error", "not_armed"), reply=lang.say(key, label=label))
    return {"ok": True, "waiting": True, "button": button, "seconds": r["seconds"],
            "reply": lang.say("ir_press_now", button=button, seconds=r["seconds"])}


HANDLERS = {"ir_remote": ir_remote}

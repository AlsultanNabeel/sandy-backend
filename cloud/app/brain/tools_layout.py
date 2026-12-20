"""`screen_layout`: arrange the app's screens from the chat and the call, the robot's call
included: put a device, a feature or one of the screen's own parts on «اليوم» or on Home control,
take one off, move one, or put the screen back as it was (`features/screen_layout`).

His words, 20 Dec 2026: every feature, however small, from every place; the app's editor and
this tool write the same arrangement. No question first: a layout is one word away from back,
and nothing leaves the phone. The phone is told at once, so the screen follows.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.features import screen_layout as SL

ACTIONS = ("show", "add", "remove", "move", "reset")
_ALL_SECTIONS = sorted({s for sections in SL.SECTIONS.values() for s in sections})
_THING = {"type": "string", "description": (
    "جهاز باسمه أو اسم من features أو sections. A device by name, a feature or a section key.")}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "screen_layout",
     "description": (
         "ترتيب شاشات التطبيق: today «اليوم» (الرئيسية) وhome «البيت» (الأجهزة). add «حطّيلي المروحة "
         "بالرئيسية»، «زيدي زر التركيز فوق»؛ remove «شيلي العادات من الرئيسية»؛ move «طلّعي الطقس لفوق»؛ "
         "reset «رجّعي الرئيسية زي ما كانت»؛ show شو عليها. اعملي فوراً بلا سؤال. "
         f"features: {', '.join(SL.FEATURES)}. sections today: {', '.join(SL.SECTIONS['today'])}; "
         f"home: {', '.join(SL.SECTIONS['home'])}. "
         "Arrange the app's screens: any device, feature or section, anywhere."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(ACTIONS)},
         "screen": {"type": "string", "enum": list(SL.SCREENS), "description": "today الرئيسية (الافتراضي)، home البيت"},
         "device": {"type": "string", "description": "جهاز من أجهزته باسمه"},
         "feature": {"type": "string", "enum": list(SL.FEATURES)},
         "section": {"type": "string", "enum": _ALL_SECTIONS},
         "place": {"type": "string", "enum": ["top", "bottom"], "description": "فوق أو تحت"},
         "position": {"type": "integer", "description": "رقم المكان من فوق، 1 أول واحد"},
         "before": {**_THING, "description": "قبل هاد العنصر. Before this item."},
         "after": {**_THING, "description": "بعد هاد العنصر. After this item."}},
         "required": ["action"]}},
]


def _named(screen: str, said: str) -> Optional[str]:
    """An item id from a word: a section of this screen, a feature, or one of his devices by
    name or label."""
    from app.brain.tools_world import _resolve_device

    key = str(said or "").strip().lower()
    if not key:
        return None
    if ":" in key and SL.split(key)[0] in SL.KINDS:
        return key
    if key in SL.SECTIONS[screen]:
        return SL.item_id("section", key)
    if key in SL.FEATURES:
        return SL.item_id("feature", key)
    device = _resolve_device(key)
    return SL.item_id("device", device["name"]) if device else None


def _target(screen: str, args: Dict[str, Any]) -> Tuple[Optional[str], str]:
    """(item id, what he said) for the item the call names."""
    for kind in ("section", "feature"):
        if args.get(kind):
            return SL.item_id(kind, str(args[kind]).strip().lower()), str(args[kind])
    if args.get("device"):
        return _named(screen, str(args["device"])), str(args["device"])
    return None, ""


def _where(screen: str, args: Dict[str, Any]) -> Dict[str, Any]:
    if args.get("place") == "top":
        return {"index": 0}
    if args.get("position") not in (None, ""):
        try:
            return {"index": max(0, int(args["position"]) - 1)}
        except (TypeError, ValueError):
            pass
    return {"before": _named(screen, args.get("before", "")) or "",
            "after": _named(screen, args.get("after", "")) or ""}


def _shown(layout: Dict[str, Any]) -> Dict[str, Any]:
    """What the model reads back: the screen's items in order, plus what can still go on it."""
    screen = layout["screen"]
    on = set(layout["items"])
    can_add = ([SL.item_id("feature", f) for f in SL.FEATURES if SL.item_id("feature", f) not in on]
               + layout["hidden"])
    return {"ok": True, "screen": screen, "items": layout["items"], "can_add": can_add}


def screen_layout(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    action = str(args.get("action") or "").strip()
    screen = str(args.get("screen") or "today").strip().lower()
    if screen not in SL.SCREENS:
        return refused(f"unknown screen {screen!r}")
    uid = ctx.user_id
    if action == "show":
        return _shown(SL.get(uid, screen))
    if action == "reset":
        return {**_shown(SL.reset(uid, screen)), "reply": lang.say("layout_reset")}
    if action not in ACTIONS:
        return refused(f"unknown action {action!r}")
    iid, said = _target(screen, args)
    if not iid:
        if said:
            return refused("not_found", reply=lang.say("not_found_named", said=said) + ".")
        return refused("nothing_named", reply=lang.say("layout_which"))
    try:
        if action == "add":
            layout = SL.add(uid, screen, iid, **_where(screen, args))
        elif action == "move":
            layout = SL.move(uid, screen, iid, **_where(screen, args))
        else:
            layout = SL.remove(uid, screen, iid)
    except ValueError:
        return refused("cannot_show", reply=lang.say("layout_cannot"))
    except LookupError:
        return refused("not_on_screen", reply=lang.say("layout_not_there"))
    return {**_shown(layout), "changed": iid}


HANDLERS = {"screen_layout": screen_layout}

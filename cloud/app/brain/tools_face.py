"""`face_show`: a number, a small table, a list or one of his pictures on her face, beside what she
says (phase nine, `features/face_cards`). Only on the robot's call (`voice.declarations` offers it
there alone, and it refuses anywhere else), with the ``face_show`` switch on. It says nothing:
she answers as she would, and the card shows with it.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.features import face_cards

_S = {"type": "string"}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "face_show",
     "description": ("اعرضي على شاشتك (وجهك) رقم كبير أو جدول صغير أو قائمة أو صورة إله، مع كلامك: بس لما "
                     "رقم أو جدول أو صورة بيساعدوه، مرة بالدور بالكتير («قديش صرفت؟» → number). "
                     "Show a big number, a small table, a list or his picture on your face, only when it helps. "
                     "number: value ≤12 حرف و unit؛ table: rows ≤4 صفوف كل صف [خانتين]؛ list: rows ≤5 أسطر؛ "
                     "title ≤24 حرف."),
     "parameters": {"type": "object", "properties": {
         "kind": {"type": "string", "enum": list(face_cards.KINDS)},
         "title": {**_S, "description": "عنوان قصير"},
         "value": {**_S, "description": "الرقم («2340»)"},
         "unit": {**_S, "description": "الوحدة («₪»، «%»)"},
         "rows": {"type": "array", "items": {"type": "array", "items": _S},
                  "description": "للجدول [[اسم، قيمة]…]؛ للقائمة [[سطر]…]"},
         "image_id": {**_S, "description": "رقم صورته (مرفق)"}},
         "required": ["kind"]}},
]


def offered(user_id: str) -> bool:
    return face_cards.offered(user_id)


def face_show(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    from app.blocks import events
    if not offered(ctx.user_id) or events.current_source() != "robot":
        return refused("her face shows only on the robot's call")
    args = dict(args or {})
    if args.get("kind") == "list" and isinstance(args.get("rows"), list):
        # A list's line may come as a one-cell row, as the live model writes arrays of arrays.
        args["rows"] = [r[0] if isinstance(r, list) and len(r) == 1 else r for r in args["rows"]]
    try:
        card = face_cards.check(args)
    except face_cards.Refused as exc:
        return refused(exc.code, reply=lang.say("face_too_long") if exc.code in ("too_long", "too_big") else "")
    shown = face_cards.send(card)
    return {"ok": True, "shown": shown, "reply": ""}


HANDLERS = {"face_show": face_show}

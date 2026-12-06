"""The rule tools (phase five): his remark becomes a rule only after his yes.

`rule_save` shows how she understood the remark, as one short rule, and waits for the yes
(`needs_confirmation`, replayed with `ctx.confirmed`); the same rule twice is kept once, and
one that takes another's place names it. `rule_list` reads them, `rule_update` pauses or
brings one back at once and waits for a yes on new words, and `rule_delete` always asks.
Offered (`SCHEMAS`, `tools.openai_tools`, `tools.declarations`) and answering only for an
account with the `rules` switch on; never a task's (`tasks.ALLOWED` only reads).
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, needs_confirmation, refused
from app.brain.matching import match_rows
from app.features import rules_store as R

_S = {"type": "string"}
_TARGET = {"id": {**_S, "description": "رقم القاعدة (#… ببلوك قواعده)"},
           "match_text": {**_S, "description": "القاعدة بكلامه، لو ما في رقم"}}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "rule_save",
     "description": ("احفظي قاعدة من تعليقه على طريقة ردّك أو شغلك («قصّري»، «بلا إيموجي»، «too long»، "
                     "«always bullet points»): text فهمك كقاعدة عامة بجملة قصيرة بلغته. بتستنى "
                     "موافقته. قاعدة بتعاكس وحدة محفوظة → replaces برقمها. تصحيح لمرة وحدة مش قاعدة."),
     "parameters": {"type": "object", "properties": {
         "text": {**_S, "description": "القاعدة بجملة قصيرة بلغته («ردودك أقصر، جملتين بالكتير»)"},
         "replaces": {**_S, "description": "رقم القاعدة اللي بتحلّ محلها، إذا بتعاكسها"}},
         "required": ["text"]}},
    {"name": "rule_list", "description": "قواعده المحفوظة («شو القواعد؟»، «what rules do you keep?»).",
     "parameters": {"type": "object", "properties": {}, "required": []}},
    {"name": "rule_update",
     "description": ("وقّفي قاعدة أو رجّعيها (status)، أو غيّري كلامها (text، بيستنى موافقته)."),
     "parameters": {"type": "object", "properties": {
         **_TARGET, "text": {**_S, "description": "الكلام الجديد، بس إذا غيّره"},
         "status": {"type": "string", "enum": [R.ACTIVE, R.PAUSED],
                    "description": "paused يوقّفها، active يرجّعها"}}, "required": []}},
    {"name": "rule_delete", "description": "انسي قاعدة نهائياً («انسي قاعدة…»، «forget the rule…»)؛ بتستنى موافقته.",
     "parameters": {"type": "object", "properties": dict(_TARGET), "required": []}},
]
NAMES = tuple(s["name"] for s in SCHEMAS)


def offered(user_id: str) -> bool:
    return R.offered(user_id)


_REFUSED = {"empty": "rule_empty", "too_long": "rule_too_long", "full": "rule_full",
            "not_saved": "rule_not_saved"}


def _no(exc: R.Refused) -> Dict[str, Any]:
    return refused(f"rule not kept: {exc.code}", reply=lang.say(_REFUSED.get(exc.code, "rule_not_saved")))


def _source(ctx: TurnCtx) -> str:
    return ctx.source if ctx.source in R.SOURCES else "chat"


def rule_save(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("rules are not on for this account")
    try:
        text = R.clean(args.get("text"))
    except R.Refused as exc:
        return _no(exc)
    found = R.same(text)
    if found:
        return {"ok": True, "id": found["id"], "reply": lang.say("rule_exists", rule=found["text"])}
    replaces = str(args.get("replaces") or "").strip() or None
    old = R.get(replaces) if replaces else None
    if replaces and old is None:
        return refused("no rule of his has that id", reply=lang.say("rule_missing"))
    if not R.room_for(replaces):
        return _no(R.Refused("full"))
    if not ctx.confirmed:
        return needs_confirmation(lang.say("rule_confirm_replace", rule=text, old=old["text"]) if old
                                  else lang.say("rule_confirm", rule=text))
    try:
        saved = R.add(text, language=lang.current(), source=_source(ctx), replaces=replaces)
    except R.Refused as exc:
        return _no(exc)
    return {"ok": True, "id": saved["rule"]["id"],
            "reply": lang.say("rule_exists" if saved["exists"] else "rule_saved", rule=saved["rule"]["text"])}


def rule_list(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("rules are not on for this account")
    rows = R.listed()
    if not rows:
        return {"ok": True, "rules": [], "reply": lang.say("rule_none")}
    shown = [{"id": r["id"], "text": r["text"], "paused": r.get("status") == R.PAUSED} for r in rows]
    return {"ok": True, "rules": shown, "reply": "\n".join(
        lang.say("rule_row_paused" if r["paused"] else "rule_row", rule=r["text"]) for r in shown)}


def _one(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """{"row"}: the rule he named, by id or by his words; a refusal the model can act on."""
    held = ctx.held_ids or []
    rule_id = held[0] if held else str(args.get("id") or "").lstrip("#")
    if rule_id:
        row = R.get(rule_id)
        return {"row": row} if row else refused("no rule of his has that id", reply=lang.say("rule_missing"))
    said = str(args.get("match_text") or "").strip()
    picked = match_rows(said, R.listed())
    if picked["status"] == "matched" and picked.get("tier") != "fuzzy":
        return {"row": picked["row"]}
    if picked["status"] == "matched":
        return refused("only a near match: ask him", closest=picked["row"]["text"],
                       reply=lang.say("rule_closest", rule=picked["row"]["text"]))
    if picked["status"] == "ambiguous":
        return refused("more than one rule matches; ask which",
                       matches=[{"id": r["id"], "text": r["text"]} for r in picked["matches"]])
    return refused("no rule of his by that name", reply=lang.say("rule_missing"))


def rule_update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("rules are not on for this account")
    found = _one(args, ctx)
    if "row" not in found:
        return found
    row, said = found["row"], []
    if args.get("text"):
        try:
            text = R.clean(args["text"])
        except R.Refused as exc:
            return _no(exc)
        if text != row["text"]:
            if not ctx.confirmed:
                return needs_confirmation(lang.say("rule_confirm_edit", old=row["text"], rule=text),
                                          ids=[row["id"]])
            row = R.update(row["id"], text=text) or row
            said.append(lang.say("rule_edited", rule=row["text"]))
    status = args.get("status")
    if status in (R.ACTIVE, R.PAUSED) and status != row.get("status"):
        try:
            row = R.update(row["id"], status=status) or row
        except R.Refused as exc:
            return _no(exc)
        said.append(lang.say("rule_paused" if status == R.PAUSED else "rule_resumed", rule=row["text"]))
    if not said:
        return refused("say status or new text", reply=lang.say("nothing_changed"))
    return {"ok": True, "id": row["id"], "reply": "\n".join(said)}


def rule_delete(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("rules are not on for this account")
    found = _one(args, ctx)
    if "row" not in found:
        return found
    row = found["row"]
    if not ctx.confirmed:
        return needs_confirmation(lang.say("rule_confirm_delete", rule=row["text"]), ids=[row["id"]])
    if not R.remove(row["id"]):
        return refused("not removed", reply=lang.say("rule_missing"))
    return {"ok": True, "id": row["id"], "reply": lang.say("rule_deleted", rule=row["text"])}

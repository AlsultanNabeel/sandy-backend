"""The rule tools (phase five): his remark becomes a rule at once, said as she understood it.

`rule_save` keeps the remark as one short rule and says it, with how to take it back («تراجعي»:
every change of a rule is kept for undo, `rules_store`); the same rule twice is kept once, and
one that takes another's place names it. `rule_list` reads them, `rule_update` pauses, brings
one back or puts new words at once, and `rule_delete` forgets it at once, all undone the same way.
Offered (`SCHEMAS`, `tools.openai_tools`, `tools.declarations`) and answering only for an
account with the `rules` switch on; never a task's (`tasks.ALLOWED` only reads).
"""

from __future__ import annotations

from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.brain.matching import match_rows
from app.features import rules_store as R
from app.utils.nlp_normalizer import LATIN_DIGITS

_S = {"type": "string"}
_TARGET = {"id": {**_S, "description": "رقم القاعدة (#… ببلوك قواعده)"},
           "match_text": {**_S, "description": "القاعدة بكلامه، لو ما في رقم"}}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "rule_save",
     "description": ("احفظي قاعدة من تعليقه على طريقة ردّك أو شغلك («قصّري»، «بلا إيموجي»، «too long»، "
                     "«always bullet points»): text فهمك كقاعدة عامة بجملة قصيرة بلغته، "
                     "بتنحفظ هلّق. قاعدة بتعاكس وحدة محفوظة → replaces برقمها. تصحيح لمرة وحدة مش قاعدة: «أقصر»، "
                     "«رسمية أكتر» بعد نص كتبتيه إله (رسالة، إعلان، وصف) تعديل لهالنص، و«ما بدي نصايح هلّق» لهالحكي."),
     "parameters": {"type": "object", "properties": {
         "text": {**_S, "description": "القاعدة بجملة قصيرة بلغته («ردودك أقصر، جملتين بالكتير»)"},
         "replaces": {**_S, "description": "رقم القاعدة اللي بتحلّ محلها، إذا بتعاكسها"}},
         "required": ["text"]}},
    {"name": "rule_list", "description": "قواعده المحفوظة («شو القواعد؟»، «what rules do you keep?»).",
     "parameters": {"type": "object", "properties": {}, "required": []}},
    {"name": "rule_update",
     "description": ("وقّفي قاعدة أو رجّعيها (status)، أو غيّري كلامها (text)."),
     "parameters": {"type": "object", "properties": {
         **_TARGET, "text": {**_S, "description": "الكلام الجديد، بس إذا غيّره"},
         "status": {"type": "string", "enum": [R.ACTIVE, R.PAUSED],
                    "description": "paused يوقّفها، active يرجّعها"}}, "required": []}},
    {"name": "rule_delete", "description": "انسي قاعدة نهائياً («انسي قاعدة…»، «forget the rule…»)؛ بترجع بالتراجع.",
     "parameters": {"type": "object", "properties": dict(_TARGET), "required": []}},
]
NAMES = tuple(s["name"] for s in SCHEMAS)


def offered(user_id: str) -> bool:
    return R.offered(user_id)


_REFUSED = {"empty": "rule_empty", "too_long": "rule_too_long", "full": "rule_full",
            "not_saved": "rule_not_saved", "same_words": "rule_same_words"}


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
    replaces = str(args.get("replaces") or "").strip().lstrip("#") or None
    old = R.get(replaces) if replaces else None
    if replaces and old is None:
        return refused("no rule of his has that id", reply=lang.say("rule_missing"))
    if not R.room_for(replaces):
        return _no(R.Refused("full"))
    try:
        saved = R.add(text, language=lang.current(), source=_source(ctx), replaces=replaces)
    except R.Refused as exc:
        return _no(exc)
    if saved["exists"]:
        return {"ok": True, "id": saved["rule"]["id"], "reply": lang.say("rule_exists", rule=saved["rule"]["text"])}
    said = (lang.say("rule_saved_replace", rule=saved["rule"]["text"], old=old["text"]) if old
            else lang.say("rule_saved", rule=saved["rule"]["text"]))
    return {"ok": True, "id": saved["rule"]["id"], "reply": lang.with_undo(said)}


def rule_list(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("rules are not on for this account")
    rows = R.listed()
    if not rows:
        return {"ok": True, "rules": [], "reply": lang.say("rule_none")}
    shown = [{"id": r["id"], "text": r["text"], "paused": r.get("status") == R.PAUSED} for r in rows]
    return {"ok": True, "rules": shown, "reply": "\n".join(
        lang.say("rule_row_paused" if r["paused"] else "rule_row", rule=r["text"]) for r in shown)}


def _one(args: Dict[str, Any]) -> Dict[str, Any]:
    """{"row"}: the rule he named, by id or by his words; a refusal the model can act on."""
    rule_id = str(args.get("id") or "").lstrip("#")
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
    found = _one(args)
    if "row" not in found:
        return found
    row, said = found["row"], []
    if args.get("text"):
        try:
            text = R.clean(args["text"])
        except R.Refused as exc:
            return _no(exc)
        if text != row["text"]:
            old = row["text"]
            try:
                row = R.update(row["id"], text=text) or row
            except R.Refused as exc:
                return _no(exc)
            said.append(lang.say("rule_edited", old=old, rule=row["text"]))
    status = args.get("status")
    if status in (R.ACTIVE, R.PAUSED) and status != row.get("status"):
        try:
            row = R.update(row["id"], status=status) or row
        except R.Refused as exc:
            return _no(exc)
        said.append(lang.say("rule_paused" if status == R.PAUSED else "rule_resumed", rule=row["text"]))
    if not said:
        return refused("say status or new text", reply=lang.say("nothing_changed"))
    return {"ok": True, "id": row["id"], "reply": lang.with_undo("\n".join(said))}


def rule_delete(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("rules are not on for this account")
    found = _one(args)
    if "row" not in found:
        return found
    row = found["row"]
    if not R.remove(row["id"]):
        return refused("not removed", reply=lang.say("rule_missing"))
    return {"ok": True, "id": row["id"], "reply": lang.with_undo(lang.say("rule_deleted", rule=row["text"]))}


# ── a suggestion's yes (`features/suggestions_store.py`) ─────────────────────
# Never offered to the model: only the held question of an offer, or the app's button, calls it.

def _timed(row: Dict[str, Any]) -> Dict[str, Any]:
    """The suggestion's ready call with its time set now: a task's first run, a repeat's start."""
    from app.brain import when as W
    from app.features import suggestions_store as S
    tool, args = row["proposal"]["tool"], dict(row["proposal"]["args"])
    at = S.next_time(row)
    if tool == "task_create":
        args["first_in_minutes"] = max(1, int((at - W.now_utc()).total_seconds() // 60))
    else:
        args.update(when=at.strftime("%Y-%m-%d %H:%M"), recurrence=row.get("cadence") or "daily")
    return {"tool": tool, "args": args}


def suggestion_accept(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """His yes to a suggestion: its ready call runs once, through `tools.execute` (traced, undone and
    logged like any tool); a second yes does nothing new."""
    from app.brain import tools
    from app.features import suggestions_store as S
    if not S.offered_to(ctx.user_id):
        return refused("routines are not on for this account", reply=lang.say("suggestion_gone"))
    # Only his yes runs it: a held question's or the app's button, both confirmed. The model is
    # never offered this tool, and a call of its own does nothing.
    if not ctx.confirmed:
        return refused("a suggestion runs only on his yes", reply=lang.say("suggestion_gone"))
    row = S.get(str(args.get("id") or ""))
    if row is None or row.get("status") in (S.DROPPED, S.EXPIRED):
        return refused("no such suggestion", reply=lang.say("suggestion_gone"))
    if row.get("status") == S.ACCEPTED:
        return {"ok": True, "id": row["id"], "reply": lang.say("suggestion_done")}
    # Taken before it runs: of two yeses at the same moment, one makes it.
    if not S.claim(row):
        return {"ok": True, "id": row["id"], "reply": lang.say("suggestion_done")}
    call = _timed(row)
    was, ctx.confirmed = ctx.confirmed, True
    try:
        made = tools.execute(call["tool"], call["args"], ctx)
    finally:
        ctx.confirmed = was
    if not made.get("ok"):
        S.unclaim(row)
        return refused("its call did not work", reply=lang.say("suggestion_failed"))
    S.accepted(row["id"], made.get("id"))
    return {"ok": True, "id": row["id"], "made": {"kind": call["tool"], "id": made.get("id")},
            "reply": made.get("reply") or lang.say("done")}


def suggestion_refused(step: Dict[str, Any], message: str) -> None:
    """His «no» to an offer: a refusal; «never» («ولا مرة», «أبداً», «never») drops it at once."""
    from app.brain.matching import match_key
    from app.features import suggestions_store as S
    words = f" {match_key(message)} "
    never = any(f" {w} " in words for w in ("ابدا", "ولا مره", "never", "ever again"))
    S.refuse(str((step.get("args") or {}).get("id") or ""), never=never)


def suggestion_let_go(step: Dict[str, Any]) -> None:
    """An offer he did not answer: not a no (`suggestions_store.ignored`)."""
    from app.features import suggestions_store as S
    S.ignored(str((step.get("args") or {}).get("id") or ""))


# ── his weekly summary by talk (`features/weekly_summary.py`), the `routines` switch ──

WEEKLY_SCHEMAS: List[Dict[str, Any]] = [
    {"name": "weekly_summary_set",
     "description": ("ملخص أسبوعه بالإيميل والإشعار: شو خلص، وشو تأخر، وشو لقت مهامه. يومه ووقته "
                     "(«لخّصيلي أسبوعي كل جمعة الساعة ٦ المسا»، «weekly summary on Sundays at 9»)، "
                     "أو off لوقفه. اللي ما قاله بيضل متل ما هو."),
     "parameters": {"type": "object", "properties": {
         "weekday": {"type": "integer", "description": "اليوم: 1 الأحد … 7 السبت"},
         "at": {**_S, "description": "الساعة HH:MM بتوقيته (٢٤ ساعة)"},
         "off": {"type": "boolean", "description": "وقّفي الملخص"}}, "required": []}},
]


def weekly_offered(user_id: str) -> bool:
    from app.features import suggestions_store as S
    return S.offered_to(user_id)


def _clock(value: Any) -> str:
    """«١٨:٠٠», «9» or «9:30» as "HH:MM"; anything else as it came (the store refuses it)."""
    text = str(value or "").strip().translate(LATIN_DIGITS)
    hour, _, minute = text.partition(":")
    if hour.isdigit() and (minute.isdigit() or not minute):
        return f"{int(hour):02d}:{int(minute or 0):02d}"
    return text


def weekly_summary_set(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """His weekly summary's day and time, or off; what he did not say stays as it was."""
    from app.features import weekly_summary as W
    if not weekly_offered(ctx.user_id):
        return refused("routines are not on for this account")
    if args.get("off"):
        W.turn_off()
        return {"ok": True, "reply": lang.say("weekly_off")}
    had = W.setting()
    weekday = args.get("weekday") if args.get("weekday") not in (None, "") else had["weekday"]
    at = _clock(args["at"]) if args.get("at") not in (None, "") else had["at"]
    if weekday is None or at is None:
        return refused("a day and a time are needed", reply=lang.say("weekly_ask"))
    try:
        now = W.set_to(int(weekday) if str(weekday).isdigit() else weekday, at)
    except W.Refused as exc:
        return refused(f"not set: {exc.code}", reply=lang.say(f"weekly_{exc.code}"))
    hour, minute = (int(x) for x in now["at"].split(":"))
    return {"ok": True, "reply": lang.say("weekly_on", day=lang.say(f"routine_day_{now['weekday']}"),
                                          time=lang.clock(hour, minute))}

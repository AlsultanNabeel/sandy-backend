"""The people he talks about, as brain tools (phase nine, `features/people_store`): who someone is
to him kept at once (`person_note`), read back (`person_recall`), forgotten at once with
«تراجعي» (`person_forget`). Two of the same name ask which one. In the chat and on the call,
with the ``people`` switch on (`tools._switched`); `prompt_rules.PEOPLE_RULE` says when.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.brain.matching import match_rows
from app.brain.when import local_text
from app.features import people_store as P

_S = {"type": "string"}
_NAME = {**_S, "description": "اسمه متل ما قاله («أحمد»، «أبو سامي»)"}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "person_note",
     "description": ("احفظي عن شخص بيعرفه هو (أهله، صحابه، زملاؤه، زباينه): مين هو إله، شو بيشتغل، "
                     "ملاحظة، وشو حكوا آخر مرة («أخوي أحمد صار مدير مشاريع»، «my colleague Sara "
                     "moved to Berlin»). مش لشخص مشهور أو عام. بتنحفظ فوراً."),
     "parameters": {"type": "object", "properties": {
         "name": _NAME,
         "relation": {**_S, "description": "مين هو إله («أخوه»، «زميله»)"},
         "work": {**_S, "description": "شو بيشتغل"},
         "note": {**_S, "description": ("ملاحظة قصيرة بتضل صحيحة عنه («عيد ميلاده ٣ أيار»، "
                                        "«بيحب القهوة»)؛ بتنحفظ مرة وحدة")},
         "talked_about": {**_S, "description": ("شو حكى عنه أو معه هالمرة بس، مش معلومة ثابتة "
                                                "(what was said this time, not a lasting fact)")}},
         "required": ["name"]}},
    {"name": "person_recall",
     "description": "شو بتعرفي عن شخص بيعرفه («مين أحمد؟»، «who is Sara?»).",
     "parameters": {"type": "object", "properties": {"name": _NAME}, "required": ["name"]}},
    {"name": "person_forget",
     "description": ("انسي شخص («انسي أحمد»، «forget Sara»)، أو ملاحظة وحدة عنه بس مع note («امسحي "
                     "ملاحظة القهوة عن أحمد»). بينحذف فوراً، و«تراجعي» بترجّعه."),
     "parameters": {"type": "object", "properties": {
         "name": _NAME, "note": {**_S, "description": "الملاحظة اللي بدّه يمسحها بس، والشخص بيضل"}},
         "required": ["name"]}},
]
NAMES = tuple(s["name"] for s in SCHEMAS)


def offered(user_id: str) -> bool:
    return P.offered(user_id)


def _choice(found: List[Dict[str, Any]], new: str = "") -> Dict[str, Any]:
    """Which of them; ``new`` is the one more he may mean, by the same name."""
    return refused("ambiguous", needs_choice=True, candidates=[
        {"id": p["id"], "text": " · ".join(t for t in (p["name"], p["relation"], p["work"]) if t)}
        for p in found[:8]] + ([{"id": P.ANOTHER, "text": new}] if new else []))


def _picked(args: Dict[str, Any]) -> str:
    ids = args.get("ids") or []
    return str(ids[0]) if isinstance(ids, list) and ids else ""


def _one(args: Dict[str, Any]):
    """(person, None) for the name he said (or the one he chose), else (None, the refusal)."""
    pid = _picked(args)
    if pid:
        person = P.get(pid)
        return (person, None) if person else (None, refused("gone", reply=lang.say("person_not_found",
                                                                                     name=args.get("name") or "")))
    found = P.find(str(args.get("name") or ""))
    if not found:
        return None, refused("not found", reply=lang.say("person_not_found", name=args.get("name") or ""))
    if len(found) > 1:
        return None, _choice(found)
    return found[0], None


def person_note(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("people are not on for this account", reply=lang.say("person_off"))
    name = str(args.get("name") or "").strip()
    try:
        person = P.note(name, relation=str(args.get("relation") or ""), work=str(args.get("work") or ""),
                        note_text=str(args.get("note") or ""), about=str(args.get("talked_about") or ""),
                        via=ctx.source, person_id=_picked(args))
    except P.Refused as exc:
        if exc.code == "ambiguous":
            return _choice(exc.slots["candidates"])
        if exc.code == "another":
            return _choice(exc.slots["candidates"], lang.say("person_another", name=name,
                                                             relation=str(args.get("relation") or "").strip()))
        slots = {"n": lang.number(P.MAX_PEOPLE)} if exc.code == "full" else exc.slots
        return refused(exc.code, reply=lang.say(f"person_{exc.code}", **slots))
    what = lang.say("sep").join(t for t in (str(args.get("relation") or "").strip(),
                                            str(args.get("work") or "").strip(),
                                            str(args.get("note") or "").strip(),
                                            str(args.get("talked_about") or "").strip()) if t)
    reply = (lang.say("person_saved", name=person["name"], what=what) if what
             else lang.say("person_saved_name", name=person["name"]))
    return {"ok": True, "id": person["id"], "reply": lang.with_undo(reply)}


def person_recall(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("people are not on for this account", reply=lang.say("person_off"))
    person, no = _one(args)
    if no:
        return no
    last = person.get("last") or {}
    return {"ok": True, "person": {"name": person["name"], "relation": person["relation"],
                                   "work": person["work"], "notes": person["notes"],
                                   "last_talked_about": last.get("about") or "",
                                   "last_at": local_text(last.get("at"))},
            "note": "what he told you of someone he knows: say only what serves his question"}


def _forget_note(person: Dict[str, Any], said: str) -> Dict[str, Any]:
    """One note of his dropped, the one ``said`` names."""
    found = match_rows(said, [{"text": n} for n in person["notes"]])
    if found["status"] != "matched" or found["tier"] == "fuzzy":
        kept = lang.say("sep").join(person["notes"])
        return refused("no such note", reply=lang.say("person_note_which", name=person["name"], notes=kept) if kept
                       else lang.say("person_no_notes", name=person["name"]))
    gone = found["row"]["text"]
    P.edit(person["id"], {"notes": [n for n in person["notes"] if n != gone]})
    return {"ok": True, "id": person["id"],
            "reply": lang.with_undo(lang.say("person_note_gone", name=person["name"], note=gone))}


def person_forget(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return refused("people are not on for this account", reply=lang.say("person_off"))
    person, no = _one(args)
    if no:
        return no
    if str(args.get("note") or "").strip():
        return _forget_note(person, str(args["note"]))
    if not P.forget(person["id"]):
        return refused("not forgotten", reply=lang.say("person_busy"))
    return {"ok": True, "id": person["id"], "reply": lang.with_undo(lang.say("person_forgot", name=person["name"]))}


HANDLERS = {"person_note": person_note, "person_recall": person_recall, "person_forget": person_forget}

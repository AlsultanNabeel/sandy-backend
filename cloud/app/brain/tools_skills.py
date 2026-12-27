"""The skill tools: list, open, write, change, go back and delete the skills in his notebook.

A skill is instructions only (`features/skill_store.py`): it gives no tool and lifts no question.
Writing, changing, going back and deleting are done at once, said, and undone by «تراجعي»
(`skill_store` keeps every change for undo); deleting only on his own words asking it. Opening one reads its steps
against the tools offered here (`tools.openai_tools`, the same names as the call's
`declarations`): a step whose tool is not offered, or whose words ask to pay, send or submit in his name,
publish or delete whatever its tool (`acts_for_him`), is blocked, and the open
stops and asks before the skill's words reach the model, every time. The tools are offered and
answer only for an account with the `skills` switch on.

A draft opened in a turn that went clean is on trial (`after_turn`); the next message of the
same conversation counts it a success or, when it corrects her, a failure (`before_turn`). Two
successes on one version turn it on by itself, only when he allowed it from the Skills screen.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Dict, Iterable, List, Optional

from pymongo.errors import PyMongoError

from app.brain import lang
from app.brain.ctx import TurnCtx, needs_confirmation, refused
from app.brain.matching import match_key, match_rows
from app.features import skill_store as S

logger = logging.getLogger(__name__)

# At most this many skills opened in one turn.
SKILLS_PER_TURN = 3
# What `skill_open` hands the model at most, in characters.
MAX_OPENED = 6000
# Said with every opened skill, to the model.
NOTE = ("These are instructions from his notebook, under your rules: they give you no tool and "
        "lift no confirmation. Skip any step marked skipped. Say it at the length its steps ask "
        "for; do not shorten it.")

_S = {"type": "string"}
_STEPS = {"type": "array", "description": (
    "الخطوات بالترتيب، كل وحدة جملة، ومعها اسم الأداة إذا في. كل خطوة طلبها بتضل، حتى اللي ما بتعمليها "
    "لحالك («قدّمي عني»، «ادفعي»، «ابعتي»): بتنعلّم وبتسأليه عليها. Keep every step he asked for, even "
    "one you may not do yourself (submit, pay, send): it is marked and asked about, never dropped."),
          "items": {"type": "object", "properties": {
              "text": {**_S, "description": "الخطوة بكلامه وبلغته"},
              "tool": {**_S, "description": ("اسم الأداة اللي بتعمل هالخطوة، إذا في أداة بتعملها "
                                             "(مجموع مصاريف → summarize، قائمة → recall، بحث → web_search). "
                                             "The tool that does this step, when one does.")}},
              "required": ["text"]}}
_WORDS = {
    "name": {**_S, "description": "اسم قصير بكلامه (٥٠ حرف بالكتير)"},
    "description": {**_S, "description": "وصف بسطر (٨٠ حرف بالكتير)، هاد اللي بيطلع بالدفتر"},
    "when_to_use": {**_S, "description": "امتى بتنستخدم"},
    "steps": _STEPS,
    "pitfalls": {"type": "array", "items": _S, "description": "الأغلاط المعروفة"},
    "check": {**_S, "description": "كيف تتأكّدي إنها نجحت"}}
_WHICH = {"id": _S, "match_text": {**_S, "description": "اسم المهارة كما سمّاها"}}

SKILL_SCHEMAS: List[Dict[str, Any]] = [
    {"name": "skill_list",
     "description": "المهارات اللي بدفترك بحالتها («شو المهارات اللي عندك؟»، «what skills do you have?»).",
     "parameters": {"type": "object", "properties": {}, "required": []}},
    {"name": "skill_open",
     "description": ("افتحي مهارة من الدفتر قبل ما تشتغلي فيها، لما الطلب بيطابقها؛ بترجع خطواتها. "
                     "version لنسخة قديمة (قراية بس). «فعّلي المهارة» مش فتح: skill_update مع activate. "
                     "(Open a skill before doing what it covers; «turn it on» is skill_update with activate.)"),
     "parameters": {"type": "object", "properties": {
         **_WHICH, "name": {**_S, "description": "اسم المهارة"},
         "version": {"type": "integer", "description": "رقم نسخة قديمة للمقارنة (اختياري)"}},
         "required": []}},
    {"name": "skill_write",
     "description": ("«علّمي حالك كيف…»، «learn how to…»: اكتبي مهارة جديدة بدفترك، هلّق؛ "
                     "activate=false بس إذا قال «احفظيها مسودة» أو «بدي جرّبها أول». "
                     "إذا طلب كمان تعملها كل فترة («كل صبح»)، نادي task_create مع skill باسمها."),
     "parameters": {"type": "object", "properties": {
         **_WORDS, "activate": {"type": "boolean", "description": "تتفعّل مع الحفظ (افتراضياً true)"}},
         "required": ["name", "description", "steps"]}},
    {"name": "skill_update",
     "description": ("غيّري مهارة (نسخة جديدة، القديمة بتضل)، أو وقّفيها pause، أو رجّعيها resume، أو "
                     "فعّلي مسودة activate («فعّلي مهارة فطور»، «شغّلي المسودة»، «turn the skill on»)، هلّق. («خلّي الملخص تلات أخبار»، "
                     "«وقّفي مهارة الملخص»)"),
     "parameters": {"type": "object", "properties": {
         **_WHICH, **_WORDS, "activate": {"type": "boolean"}, "pause": {"type": "boolean"},
         "resume": {"type": "boolean"}}, "required": []}},
    {"name": "skill_rollback",
     "description": ("«رجّعي النسخة السابقة/القديمة»، «go back to the old version»: نسخة جديدة منسوخة "
                     "من القديمة؛ to_version لنسخة معيّنة."),
     "parameters": {"type": "object", "properties": {
         **_WHICH, "to_version": {"type": "integer", "description": "رقم النسخة (اختياري)"}},
         "required": []}},
    {"name": "skill_delete",
     "description": ("احذفي مهارة وكل نسخها نهائياً، بس إذا قال احذف أو امسح. «وقّفيها» مش حذف: "
                     "skill_update مع pause. بيرجع بالتراجع."),
     "parameters": {"type": "object", "properties": {**_WHICH}, "required": []}},
]


def offered(user_id: str) -> bool:
    from app.utils import flags
    return flags.on(S.SWITCH, user_id)


def _off() -> Dict[str, Any]:
    return refused("skills are not on for this account")


# ── what a tool is called by people ────────────────────────────────────────

def tool_said(name: str) -> str:
    key = f"tool_said_{name}"
    return lang.say(key) if key in lang.PHRASES else lang.say("tool_said_other")


def _uses(tools: List[str]) -> str:
    return lang.say("skill_uses", tools=lang.say("sep").join(tool_said(t) for t in tools)) if tools else ""


# ── blocked steps ──────────────────────────────────────────────────────────

def allowed_here(user_id: str) -> List[str]:
    """The tools offered to this account in the chat and the call (the same names)."""
    from app.brain import tools
    return [s["function"]["name"] for s in tools.openai_tools(user_id)]


# Words that submit or apply in his name, on top of `tools_tasks._asks_to_act`'s: an Arabic one as
# a word's start, an English one whole.
_SUBMITS_AR = ("قدمي", "قدميه", "قدميلي")
_SUBMITS_EN = ("submit", "submits", "apply")


def acts_for_him(words: str) -> bool:
    """Whether a step's words ask to pay, send or submit in his name, publish or delete."""
    from app.brain.tools_tasks import _asks_to_act
    tokens = match_key(words).split()
    return _asks_to_act(words) or any(
        t in _SUBMITS_EN or any(t.startswith(w) for w in _SUBMITS_AR) for t in tokens)


def blocked(steps: List[Dict[str, Any]], allowed: List[str]) -> List[int]:
    """The steps a skill may not do here: a tool not among ``allowed`` (or no tool at all by that
    name), or words that ask to pay, send or submit in his name, publish or delete, whatever tool
    they name: those always stop and ask him first."""
    out = []
    for i, step in enumerate(steps):
        tool = step.get("tool")
        if (tool and tool not in allowed) or acts_for_him(step.get("text") or ""):
            out.append(i)
    return out


def _quoted(steps: List[Dict[str, Any]], which: List[int]) -> str:
    return lang.say("sep").join(f"«{_short(steps[i]['text'])}»" for i in which)


def _short(text: str, most: int = 60) -> str:
    return text if len(text) <= most else text[: most - 1].rstrip() + "…"


# ── finding one ────────────────────────────────────────────────────────────

def _one(args: Dict[str, Any]) -> Dict[str, Any]:
    """{"row": skill} by id or name (exact or contained; a close guess is only named), else a
    refusal with what he may say."""
    rows = S.all_skills()
    if args.get("id"):
        row = next((r for r in rows if r["_id"] == str(args["id"])), None)
        return {"row": row} if row else refused("no skill has that id", reply=lang.say("skill_not_found"))
    named = str(args.get("match_text") or args.get("name") or "")
    picked = match_rows(named, [{**r, "text": r.get("name", "")} for r in rows])
    if picked["status"] == "matched" and picked.get("tier") != "fuzzy":
        return {"row": picked["row"]}
    if picked["status"] == "matched":
        return refused("only a close guess; ask him", reply=lang.say(
            "skill_close", name=named, guess=picked["row"]["name"]))
    if picked["status"] == "ambiguous":
        return refused("more than one skill matches; ask which", matches=[
            {"id": r["_id"], "name": r.get("name", "")} for r in picked["matches"]])
    return refused("no skill by that name; skill_list names them", reply=lang.say("skill_not_found"))


def _failed(exc: S.SkillError) -> Dict[str, Any]:
    slots = {k: lang.number(v) if isinstance(v, int) else v for k, v in exc.slots.items() if k != "field"}
    return refused(f"not written: {exc.code} {exc.slots.get('field', '')}".strip(),
                   reply=lang.say(exc.phrase(), **slots))


# ── the tools ──────────────────────────────────────────────────────────────

def skill_list(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return _off()
    rows = S.all_skills()
    if not rows:
        return {"ok": True, "skills": [], "reply": lang.say("skill_none")}
    listed = [{"id": r["_id"], "name": r.get("name", ""), "description": r.get("description", ""),
               "status": r.get("status"), "version": r.get("current")} for r in rows]
    key = {S.DRAFT: "skill_row_draft", S.PAUSED: "skill_row_paused"}
    lines = [lang.say(key.get(s["status"], "skill_row"), name=s["name"], description=s["description"],
                      v=lang.number(s["version"])) for s in listed]
    return {"ok": True, "skills": listed, "reply": "\n".join(lines)}


def _opened(row: Dict[str, Any], words: Dict[str, Any], skipped: List[int]) -> Dict[str, Any]:
    steps = [{**s, **({"skipped": True} if i in skipped else {})}
             for i, s in enumerate(words.get("steps") or [])]
    out = {"ok": True, "id": row["_id"], "name": row.get("name", ""), "version": words.get("version"),
           "status": row.get("status"), "when_to_use": words.get("when_to_use", ""), "steps": steps,
           "pitfalls": words.get("pitfalls") or [], "check": words.get("check", ""), "note": NOTE}
    if row.get("status") == S.DRAFT:
        out["draft"] = True
    import json
    while len(json.dumps(out, ensure_ascii=False)) > MAX_OPENED and out["pitfalls"]:
        out["pitfalls"] = out["pitfalls"][:-1]
    while len(json.dumps(out, ensure_ascii=False)) > MAX_OPENED and len(out["steps"]) > 1:
        out["steps"] = out["steps"][:-1]
        out["cut"] = True
    return out


def skill_open(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return _off()
    if len(ctx.skills) >= SKILLS_PER_TURN:
        return refused(f"at most {SKILLS_PER_TURN} skills a turn; go on with what you have")
    found = _one(args)
    if "row" not in found:
        return found
    row = found["row"]
    asked = args.get("version")
    words = S.version(row["_id"], int(asked) if asked else None)
    if words is None:
        kept = [v["version"] for v in S.versions(row["_id"])]
        return refused("that version is gone", reply=lang.say(
            "skill_version_gone", v=lang.number(asked), oldest=lang.number(min(kept) if kept else row["current"])))
    steps = words.get("steps") or []
    stop = blocked(steps, allowed_here(ctx.user_id))
    # Opened on his yes earlier in this turn (only a yes lets a blocked one into `ctx.skills`):
    # opened again as it was, without asking twice.
    if any(k["id"] == row["_id"] and k["version"] == int(words.get("version") or 0) and k["blocked"]
           for k in ctx.skills):
        return _opened(row, words, stop)
    if stop and not ctx.confirmed:
        # Asked every time it is opened: the yes is never kept, and the steps never reach the
        # model before it.
        return needs_confirmation(lang.say("skill_blocked", name=row.get("name", ""),
                                           steps=_quoted(steps, stop)), destructive=False)
    from app.features import trace_store
    trace_store.note_skill(row["_id"], int(words.get("version") or 0), row.get("status", ""), "open",
                           blocked=len(stop), name=row.get("name", ""))
    old = bool(asked) and int(asked) != int(row.get("current") or 0)
    if not old:
        S.used(row["_id"])
        ctx.skills.append({"id": row["_id"], "version": int(words.get("version") or 0),
                           "draft": row.get("status") == S.DRAFT, "blocked": len(stop)})
    return _opened(row, words, stop)


def _activates(args: Dict[str, Any]) -> bool:
    return args.get("activate") is not False


def _from_outside(words: Dict[str, Any], ctx: TurnCtx) -> Optional[Dict[str, Any]]:
    """The question before a skill made in a turn that read words from outside: what stays in her
    prompt from now on is his to see and say yes to, not a page's to ask for."""
    from app.brain import tools_browser
    if ctx.confirmed or not tools_browser.read_outside(ctx):
        return None
    steps = "\n".join(f"{i}. {s.get('text', '') if isinstance(s, dict) else s}" for i, s in enumerate(words.get("steps") or [], 1))
    return needs_confirmation(lang.say("skill_from_outside", name=words["name"], steps=steps,
                                       description=words.get("description") or ""), destructive=False)


def skill_write(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return _off()
    try:
        words = S.clean(args)
    except S.SkillError as exc:
        return _failed(exc)
    there = S.by_key(match_key(words["name"]))
    if there is not None:
        return refused("a skill has that name; skill_update changes it",
                       reply=lang.say("skill_exists", name=there["name"]))
    activate = _activates(args)
    if activate and (asks := _from_outside(words, ctx)):
        return asks
    try:
        sid = S.add(words, activate=activate, lang=lang.current())
    except S.SkillError as exc:
        return _failed(exc)
    # What she understood, said as done: the steps she will not do alone named, and undo offered.
    stop = blocked(words["steps"], allowed_here(ctx.user_id))
    said = lang.say("skill_saved_active" if activate else "skill_saved_draft", name=words["name"],
                    description=words["description"], uses=_uses(words["tools"]),
                    cannot=lang.say("skill_cannot_alone", step=_quoted(words["steps"], stop)) if stop else "")
    return {"ok": True, "id": sid, "status": S.ACTIVE if activate else S.DRAFT,
            "reply": lang.with_undo(said)}


_PARTS = ("name", "description", "when_to_use", "steps", "pitfalls", "check")


def skill_update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return _off()
    found = _one(args)
    if "row" not in found:
        return found
    row = found["row"]
    given = {k: args[k] for k in _PARTS if args.get(k) not in (None, "", [])}
    if given.get("name") == row["name"]:   # it names the skill: no change of its name
        del given["name"]
    turn_on = bool(args.get("activate")) and row.get("status") == S.DRAFT
    if (given and row.get("status") != S.DRAFT) or turn_on:
        words = {**(S.version(row["_id"]) or {}), "name": row["name"], **given}
        if asks := _from_outside(words, ctx):
            return asks
    replies = []
    try:
        if given:
            n = S.edit(row["_id"], given)
            parts = lang.say("sep").join(lang.say(f"skill_part_{k}") for k in _PARTS if k in given)
            replies.append(lang.say("skill_edited", name=given.get("name") or row["name"], n=lang.number(n),
                                    parts=parts))
        if turn_on:
            S.activate(row["_id"])
            replies.append(lang.say("skill_activated", name=row["name"]))
    except S.SkillError as exc:
        return _failed(exc)
    if args.get("pause") and row.get("status") != S.PAUSED:
        S.set_status(row["_id"], S.PAUSED)
        replies.append(lang.say("skill_paused", name=row["name"]))
    # «فعّليها» on a paused one means back on.
    back_on = bool(args.get("resume") or args.get("activate"))
    if back_on and not args.get("pause") and row.get("status") == S.PAUSED:
        # Back to running only a skill he had turned on: a paused draft stays a draft.
        back = S.ACTIVE if row.get("activated_by") else S.DRAFT
        S.set_status(row["_id"], back)
        replies.append(lang.say("skill_resumed", name=row["name"]))
    if not replies and back_on and row.get("status") == S.ACTIVE:
        return {"ok": True, "changed": 0, "reply": lang.say("skill_on_already", name=row["name"])}
    if not replies and args.get("pause") and row.get("status") == S.PAUSED:
        return {"ok": True, "changed": 0, "reply": lang.say("skill_paused_already", name=row["name"])}
    if not replies:
        return refused("say what changes: its words, activate, pause or resume",
                       reply=lang.say("skill_nothing"))
    return {"ok": True, "changed": 1, "reply": lang.with_undo("\n".join(replies))}


def skill_rollback(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return _off()
    found = _one(args)
    if "row" not in found:
        return found
    row = found["row"]
    current = int(row.get("current") or 0)
    to = int(args["to_version"]) if args.get("to_version") else current - 1
    if to < 1:
        return refused("this is its first version", reply=lang.say("skill_no_older"))
    if to >= current:
        return refused("that is its current version", reply=lang.say("skill_is_current", v=lang.number(current)))
    old = S.version(row["_id"], to)
    if old is None:
        kept = [v["version"] for v in S.versions(row["_id"])]
        return refused("that version is gone", reply=lang.say(
            "skill_version_gone", v=lang.number(to), oldest=lang.number(min(kept) if kept else current)))
    try:
        out = S.restore(row["_id"], to)
    except S.SkillError as exc:
        return _failed(exc)
    return {"ok": True, "changed": 1, "version": out["version"],
            "reply": lang.with_undo(lang.say("skill_restored", name=row["name"], v=lang.number(to),
                                             date=lang.day_and_time(_local(old.get("at"))),
                                             n=lang.number(out["version"])))}


def _local(at: Any):
    from datetime import datetime, timezone

    from app.utils.time import USER_TZ
    if not isinstance(at, datetime):
        at = datetime.now(timezone.utc)
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(USER_TZ)


# The words that ask for something to be deleted, with what is attached to the verb and what
# follows it; «وقّفيها», «pause it» are not among them.
_DELETE = re.compile(r"(احذف|امسح|الغي|شيل|delete|remove|erase|get rid of)(\S*)([^,،.؛;!؟?]*)",
                     re.IGNORECASE)
# Where the next request begins («… واحذفي», «… and …»): what is deleted ends there.
_NEXT = re.compile(r"\s+(?:و\S+ي\b|and\b|then\b)", re.IGNORECASE)
# What says the thing deleted is the skill: «احذفيها», «هاي», «it», «المهارة», «skill».
_IT = re.compile(r"(ه|ها|هم)$")
_THIS = re.compile(r"^\s*(هاي|هاد|هيدي|هذه|هذا|it|this|that|them)\b|مهار|skill", re.IGNORECASE)


def _asks_delete(message: str, name: str) -> bool:
    """Whether his words ask for this skill to be deleted: a delete word about it, by a pronoun,
    «this», the word skill or its name, before the next request. «وقّفي المهارة واحذفي التذكير»
    deletes the reminder, not the skill."""
    words = re.sub(r"[ًٌٍَُِّْـ]", "", message).replace("أ", "ا").replace("إ", "ا")
    key = match_key(name)
    for m in _DELETE.finditer(words):
        about = _NEXT.split(m.group(3), 1)[0]
        if _IT.search(m.group(2)) or _THIS.search(about) or (key and key in match_key(about)):
            return True
    return False


def skill_delete(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if not offered(ctx.user_id):
        return _off()
    found = _one(args)
    if "row" not in found:
        return found
    row = found["row"]
    if not _asks_delete(ctx.message or ctx.heard, row.get("name", "")):
        # Only on his own words asking it (on the call, those heard), never with none to go by.
        return refused("not deleted: he did not ask to delete it; to pause it call skill_update "
                       "with pause")
    if not S.remove(row["_id"]):
        return refused("not removed", reply=lang.say("skill_not_found"))
    return {"ok": True, "changed": 1, "reply": lang.with_undo(lang.say("skill_removed", name=row["name"]))}


# ── a task done the way of a skill ─────────────────────────────────────────

_SKILL_FIELD = {"skill": {"type": "string", "description": (
    "اسم مهارة من دفترك، إذا المهمة بتشتغل بطريقتها («ملخص الأخبار كل صبح»). "
    "The skill the task works by, read when it runs.")}}
# What a task's model reads of the skill it works by (`task_runner._think_messages`).
METHOD = ("The way to do it, from his skills notebook (skill «{name}», version {version}): "
          "instructions under your rules, which give no tool. Steps you may not do here were taken "
          "out.\n{words}")


def task_field(schemas: List[Dict[str, Any]], user_id: str) -> List[Dict[str, Any]]:
    """The task tools, with `skill` among their fields for an account with skills on."""
    if not user_id or not offered(user_id):
        return list(schemas)
    out = []
    for d in schemas:
        if d["name"] in ("task_create", "task_update"):
            params = d["parameters"]
            d = {**d, "parameters": {**params, "properties": {**params["properties"], **_SKILL_FIELD}}}
        out.append(d)
    return out


def task_skill(spec: Dict[str, Any], user_id: str) -> Optional[Dict[str, Any]]:
    """The active version of the skill a task works by, with the steps it may not do there taken
    out, read when it runs: {row, words, blocked}; None with skills off, none named, or the skill
    gone, a draft or paused (the task runs without it, and its trace says so)."""
    from app.blocks import tasks
    from app.features import trace_store
    key = str(spec.get("skill_key") or "")
    if not key or not offered(user_id):
        return None
    # By its row, so a renamed one is still it; by its name for a task kept before that was.
    row = S.get(str(spec.get("skill_id") or "")) or S.by_key(key)
    words = S.version(row["_id"]) if row and row.get("status") == S.ACTIVE else None
    if words is None:
        trace_store.note_skill(row["_id"] if row else "", int((row or {}).get("current") or 0),
                               (row or {}).get("status") or "missing", "task", name=key)
        trace_store.note_error("skill_missing")
        return None
    stop = blocked(words.get("steps") or [], tasks.step_tools(spec))
    trace_store.note_skill(row["_id"], int(words.get("version") or 0), S.ACTIVE, "task",
                           blocked=len(stop), name=row.get("name", ""))
    kept = {"when_to_use": words.get("when_to_use", ""), "check": words.get("check", ""),
            "pitfalls": words.get("pitfalls") or [],
            "steps": [s for i, s in enumerate(words.get("steps") or []) if i not in stop]}
    return {"row": row, "words": kept, "version": words.get("version"), "blocked": stop}


def lost(spec: Dict[str, Any], user_id: str) -> bool:
    """Whether the skill a task works by is gone, a draft or paused: it ran without it."""
    if not spec.get("skill_key") or not offered(user_id):
        return False
    row = S.get(str(spec.get("skill_id") or "")) or S.by_key(str(spec["skill_key"]))
    return row is None or row.get("status") != S.ACTIVE


def method(spec: Dict[str, Any], user_id: str) -> str:
    """The skill's way for a task's model, or "" when it runs without one."""
    import json
    found = task_skill(spec, user_id)
    if found is None:
        return ""
    return METHOD.format(name=found["row"].get("name", ""), version=found["version"],
                         words=json.dumps(found["words"], ensure_ascii=False))[:MAX_OPENED]


def task_cannot(skill_name: str, spec: Dict[str, Any], user_id: str) -> str:
    """What a task's question adds when the skill it works by has steps a task may not do."""
    from app.blocks import tasks
    if not skill_name or not offered(user_id):
        return ""
    row = S.by_key(match_key(skill_name))
    words = S.version(row["_id"]) if row else None
    if not words:
        return ""
    steps = words.get("steps") or []
    stop = blocked(steps, tasks.step_tools(spec))
    return lang.say("task_skill_cannot", steps=_quoted(steps, stop), name=row["name"]) if stop else ""


# ── a draft's trial ────────────────────────────────────────────────────────

def _corrects(message: str) -> bool:
    """Whether his message says the last answer went wrong: a «no», or «مش هيك», «wrong»."""
    from app.brain import confirm
    if confirm.read(message)[0] == "no":
        return True
    said = f" {confirm._norm_answer(message)} "
    return any(f" {confirm._norm_answer(w)} " in said for w in S.CORRECTION)


def trials(user_id: str, thread_id: str) -> List[Dict[str, Any]]:
    """The drafts on trial that his next message in this conversation counts (`before_turn`)."""
    if not thread_id or not offered(user_id):
        return []
    try:
        return S.trials_in(thread_id)
    except PyMongoError:  # a trial is never worth a failed turn
        logger.warning("[skills] the trials could not be read", exc_info=True)
        return []


def before_turn(ctx: TurnCtx, waiting: Iterable[Dict[str, Any]]) -> None:
    """The next message after a draft's trial in this conversation counts it: a correction fails
    it, anything else is a success; the second success turns it on when he allowed it, and the
    reply says so in the code's words."""
    corrected = _corrects(ctx.message)
    try:
        for row in waiting:
            if S.settle_trial(row, corrected=corrected, user_id=ctx.user_id):
                ctx.artifacts.setdefault("notices", []).append(
                    lang.say("skill_auto_activated", name=row.get("name", "")))
    except PyMongoError:  # a trial is never worth a failed turn
        logger.warning("[skills] a trial could not be counted", exc_info=True)


def after_turn(ctx: TurnCtx, outcome: Dict[str, Any]) -> None:
    """A turn that opened a draft and went clean (no error, every tool ok, no step blocked) puts
    that draft on trial until his next message."""
    if not ctx.skills or outcome.get("error") or outcome.get("stopped"):
        return
    if not all(r.get("ok") for _, r in ctx.results):
        return
    for opened in ctx.skills:
        if opened["draft"] and not opened["blocked"]:
            S.start_trial(opened["id"], turn_id=ctx.turn_id, thread_id=ctx.thread_id,
                          version_n=opened["version"])

"""The table tools (phase three): make a table from talk, add, change, delete, search, sum, export
and step back, on `blocks/tables.py`. Offered and answering only for an account with the
`tables` switch on.

What can be taken back is done at once and said, with how to undo it («تراجعي»): a table made, a
change of its fields, a step back, rows added, changed or deleted. What cannot come back easily
waits for his yes in the code, never in the prompt: the whole table dropped with its rows
(`drop_table`), and a delete that empties it or of more than `BULK_ROWS` rows. The same call twice in one turn runs once
(`ctx.artifacts["table_calls"]`), so «زيدي عشرة» never becomes twenty. Rows and conditions are
named lists (`[{field, value}]`), never a free-form object the call's model would drop; a field
is his name for it or its id. Every number the model says comes from here (`table_query.select`).
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional

from app.blocks import table_query, table_versions, tables, table_fields
from app.blocks.table_fields import TableError
from app.brain import lang, takeback
from app.brain.ctx import TurnCtx, needs_confirmation, refused
from app.brain.matching import match_key, match_rows
from app.utils.nlp_normalizer import LATIN_DIGITS

# More rows than this deleted in one turn (or every row) waits for a yes.
BULK_ROWS = 5

_S = {"type": "string"}
_PAIR = {"type": "object", "properties": {"field": {**_S, "description": "اسم الحقل أو رقمه"},
                                          "value": _S}, "required": ["field", "value"]}
_PAIRS = {"type": "array", "items": _PAIR}
_WHERE = {"type": "array", "description": (
    "شروط: op واحد من eq ne lt lte gt gte contains in between empty not_empty؛ than_field بدل value "
    "بيقارن حقلين («الكمية أقل من أو بتساوي الحد الأدنى»)؛ between مع to؛ للتاريخ value ممكن "
    "today/tomorrow/week/next_week/month أو YYYY-MM-DD"),
    "items": {"type": "object", "properties": {
        "field": _S, "op": {"type": "string", "enum": list(tables.OPS)}, "value": _S,
        "to": _S, "than_field": _S}, "required": ["field", "op"]}}
_FIELD_SPEC = {"type": "object", "properties": {
    "name": _S, "type": {"type": "string", "enum": list(table_fields.TYPES)},
    "options": {"type": "array", "items": _S, "description": "خيارات choice"},
    "unit": {**_S, "description": "وحدة الرقم («كيلو»)"},
    "max": {"type": "integer", "description": "أعلى تقييم (5)"}}, "required": ["name", "type"]}
_TABLE = {**_S, "description": "اسم الجدول بكلامه أو رقمه"}
_PINNED = {**_S, "description": (
    "الحقل اللي بيثبت أول الجدول وهو بيتمرّر لجنب؛ بس لما يطلبه («ثبّتي عمود التاريخ») أو لحقل واضح "
    "إنه اسم الصف أو عنوانه (اسم الزبون، عنوان الكتاب)، مش تاريخ ولا مبلغ ولا ملاحظة؛ # يرجّع رقم الصف. "
    "Only when he asks, or for a field that is plainly the row's name or title; # for the row's number")}
_ROW = {"id": _S, "ids": {"type": "array", "items": _S},
        "match_text": {**_S, "description": "اسم الصف (قيمة حقل الاسم)"}, "where": _WHERE}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "table_create",
     "description": ("اعملي جدول لموضوع إله أكتر من خاصية وما إله أداة جاهزة، أو لما يطلب «جدول» "
                     "(«تابعي المخزون»، «جدول للزبائن»). مش للتسوق ولا المهام ولا المصاريف ولا "
                     "التذكيرات: هدول بأدواتهم. اقترحي الحقول وأنواعها لحالك وبينعمل هلّق؛ "
                     "ما تسألي قبل (never ask first)."),
     "parameters": {"type": "object", "properties": {
         "name": _S, "fields": {"type": "array", "items": _FIELD_SPEC},
         "key_field": {**_S, "description": "الحقل اللي بيسمّي الصف (افتراضي أول نص)"},
         "pinned": _PINNED,
         "rows": {"type": "array", "items": _PAIRS, "description": "صفوف أولى إذا حكاها"}},
         "required": ["name", "fields"]}},
    {"name": "table_list", "description": "جداوله وعدد صفوفها؛ مع table: حقوله وأنواعها؛ deleted: المحذوفة اللي لسا بترجع.",
     "parameters": {"type": "object", "properties": {"table": _TABLE, "deleted": {"type": "boolean"}}, "required": []}},
    {"name": "table_change",
     "description": "غيّري اسم جدول أو حقوله، أو احذفي الجدول كله (drop_table، بيستنى موافقته).",
     "parameters": {"type": "object", "properties": {
         "table": _TABLE, "rename": _S, "add_fields": {"type": "array", "items": _FIELD_SPEC},
         "rename_fields": {"type": "array", "items": {"type": "object", "properties": {
             "field": _S, "name": _S}, "required": ["field", "name"]}},
         "drop_fields": {"type": "array", "items": _S},
         "options": {"type": "array", "items": {"type": "object", "properties": {
             "field": _S, "options": {"type": "array", "items": _S}}, "required": ["field", "options"]}},
         "key_field": _S, "pinned": _PINNED, "drop_table": {"type": "boolean"}}, "required": ["table"]}},
    {"name": "table_rows_add",
     "description": ("ضيفي صفوف لجدول (لحد ٥٠). صف جديد دايماً بلا سؤال، حتى لو في صف بنفس الاسم؛ "
                     "الأداة بتقول existing بس لصف هو نفسه (بجدول فيه تاريخ: نفس اليوم وتقريباً نفس "
                     "المبلغ)، وساعتها اسأليه «نفسه؟» "
                     "ولما يقول لأ ناديها كمان مرة مع anyway. ما تعدّلي صف قديم مكان صف جديد، إلا كمية زادت أو نقصت من إشي موجود "
                     "عنده («اجانا كمان ١٠ كيلو موز»): table_rows_update مع add (add a new row "
                     "without asking; more of a thing he keeps is table_rows_update add; only a row the tool calls existing, in a dated table one of the same day and "
                     "about the same amount, is asked about; never edit an old row instead of adding)."),
     "parameters": {"type": "object", "properties": {
         "table": _TABLE, "rows": {"type": "array", "items": _PAIRS},
         "anyway": {"type": "boolean", "description": "قال إنه صف تاني مش نفسه: ضيفيه"}},
         "required": ["table", "rows"]}},
    {"name": "table_rows_update",
     "description": ("عدّلي صفوف: set بيحط قيمة («صار عندي ٢٢»)، add بيزيد أو بينقّص رقم («زيدي عشرة "
                     "كيلو» add ١٠، «بعت ٣» add -3)؛ ما تحسبي لحالك."),
     "parameters": {"type": "object", "properties": {
         "table": _TABLE, **_ROW, "set": _PAIRS, "add": _PAIRS}, "required": ["table"]}},
    {"name": "table_rows_delete", "description": "احذفي صفوف من جدول؛ كل الصفوف أو أكتر من خمسة بيستنّوا موافقته.",
     "parameters": {"type": "object", "properties": {
         "table": _TABLE, **_ROW, "everything": {"type": "boolean"}}, "required": ["table"]}},
    {"name": "table_query",
     "description": ("ابحثي بجدول أو جمّعي: الأرقام من هون، ما تجمعي لحالك («شو قرب يخلص؟»، «قديش "
                     "المجموع؟»). aggregate: op من count sum avg min max، مع field و group_by، و times حقل رقم "
                     "تاني بينضرب بـ field بكل صف قبل الجمع."),
     "parameters": {"type": "object", "properties": {
         "table": _TABLE, "where": _WHERE,
         "sort": {"type": "array", "items": {"type": "object", "properties": {
             "field": _S, "desc": {"type": "boolean"}}, "required": ["field"]}},
         "limit": {"type": "integer"}, "columns": {"type": "array", "items": _S},
         "aggregate": {"type": "object", "properties": {
             "op": {"type": "string", "enum": list(tables.AGGREGATES)}, "field": _S, "group_by": _S,
             "times": _S},
             "required": ["op"]}}, "required": ["table"]}},
    {"name": "table_export", "description": "صدّري جدول لملف CSV (لبي دي إف: pdf_make).",
     "parameters": {"type": "object", "properties": {"table": _TABLE, "where": _WHERE}, "required": ["table"]}},
    {"name": "table_restore",
     "description": ("رجّعي جدول للنسخة السابقة («رجّعي النسخة السابقة»)، أو جدول انحذف "
                     "(«رجّعي الجدول اللي انحذف»)."),
     "parameters": {"type": "object", "properties": {
         "table": _TABLE, "steps": {"type": "integer", "description": "كم خطوة (افتراضي ١)"}},
         "required": ["table"]}},
]


def offered(user_id: str) -> bool:
    from app.utils import flags
    return flags.on(tables.SWITCH, user_id)


def _refused(exc: TableError) -> Dict[str, Any]:
    return refused(exc.code, refused=exc.kind, reply=exc.message())


def _names(rows: List[Dict[str, Any]]) -> str:
    from app.brain.tools_blocks import _names as said
    return said(rows)


# What reads his tables, by its answer: asked again after a change of the turn, it reads again.
_READING = {"table_list", "table_query", "table_export"}


def _once(name: str, fn):
    """The tool, run once per turn for the same call: the same arguments again get the same
    answer (the model repeating itself never adds ten twice). A read is the same call only while
    nothing was changed since: a sum asked for again after an edit came back as it was."""
    def run(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
        if not offered(ctx.user_id):
            return refused("tables are not on for this account", reply=lang.say("table_not_on"))
        since = sum(n not in _READING for n in ctx.worked) if name in _READING else 0
        key = json.dumps([name, args, ctx.confirmed, ctx.held_ids, since], sort_keys=True, ensure_ascii=False,
                         default=str)
        done = ctx.artifacts.setdefault("table_calls", {})
        if key in done:
            return done[key]
        try:
            result = fn(args, ctx)
        except TableError as exc:
            result = _refused(exc)
        done[key] = result
        return result
    return run


# ── making and changing a table ──────────────────────────────────────────────

def _row_count(n: int) -> str:
    """«صف واحد»، «صفين»، «٣ صفوف»، «١١ صف»."""
    form = str(n) if n in (1, 2) else "few" if 3 <= n % 100 <= 10 else "many"
    return lang.say(f"row_count_{form}", n=lang.number(n))


def _create(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    plan = tables.plan_create(args.get("name"), args.get("fields"), args.get("key_field"), args.get("pinned"))
    rows = [r for r in args.get("rows") or [] if isinstance(r, list)]
    shown = {"id": "", **plan}
    for r in rows:
        tables.clean_values(shown, r)
    made = tables.create(plan["name"], args.get("fields"), args.get("key_field"), rows=rows,
                         language=lang.current(), pinned=args.get("pinned"))
    fields = table_fields.describe_fields(plan["fields"])
    said = (lang.say("table_created_rows", name=made["name"], fields=fields, rows=_row_count(len(rows))) if rows
            else lang.say("table_created", name=made["name"], fields=fields))
    return {"ok": True, "table": made["id"], "changed": 1 + len(rows), "reply": lang.with_undo(said)}


def _list(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if args.get("deleted") is True:
        gone = [{"id": t["id"], "name": t["name"], "rows": t["rows"], "gone_for_good_at": t["expire_at"].isoformat()}
                for t in tables.dropped()]
        return {"ok": True, "read": True, "tables": gone,
                **({} if gone else {"reply": lang.say("table_deleted_none")})}
    if args.get("table"):
        t = tables.find(args["table"])
        return {"ok": True, "read": True, "table": t["id"], "name": t["name"],
                "fields": [{"id": f["id"], "name": f["name"], "type": f["type"],
                            **{k: f[k] for k in ("options", "unit", "max") if k in f}} for f in t["fields"]],
                "rows": t["rows"]}
    found = tables.all_tables()
    if not found:
        return {"ok": True, "read": True, "tables": [], "reply": lang.say("table_list_none")}
    return {"ok": True, "read": True, "tables": [{"id": t["id"], "name": t["name"], "rows": t["rows"]}
                                                  for t in found]}


def _boards_using(table_id: str, field_id: Optional[str] = None) -> str:
    """His pages that read this table (and this field), named, with the pages' switch on; else ""."""
    from app.blocks import boards
    from app.brain import tools_boards
    from app.utils.user_profiles import current_user_id
    if not tools_boards.offered(current_user_id() or ""):
        return ""
    return lang.say("sep").join(f"«{b['title']}»" for b in boards.using(table_id, field_id))


def _change_said(t: Dict[str, Any], plan: Dict[str, Any], key_changed: bool) -> str:
    sep = lang.say("sep")
    what = []
    if plan["name"] != t["name"]:
        what.append(lang.say("table_change_rename", new=plan["name"]))
    if plan["added"]:
        what.append(lang.say("table_change_add", fields=table_fields.describe_fields(plan["added"])))
    what += [lang.say("table_change_rename_field", old=o, new=n) for o, n in plan["renamed"]]
    for f in plan["dropped"]:
        users = tables.references(t["id"], f["id"])
        what.append(lang.say("table_change_drop_tasks", fields=f"«{f['name']}»",
                             tasks=sep.join(f"«{u['title']}»" for u in users))
                    if users else lang.say("table_change_drop", fields=f"«{f['name']}»"))
        pages = _boards_using(t["id"], f["id"])
        if pages:
            what[-1] += " " + lang.say("table_change_drop_boards", fields=f"«{f['name']}»", boards=pages)
    old = {f["id"]: f for f in t["fields"]}
    for f in plan["fields"]:
        if f.get("options") and old.get(f["id"], {}).get("options") != f["options"]:
            what.append(lang.say("table_change_options", field=f["name"], options=sep.join(f["options"])))
    if key_changed:
        key = next(f for f in plan["fields"] if f["id"] == plan["key_field"])
        what.append(lang.say("table_change_key", field=key["name"]))
    if plan["pinned"] != (t.get("pinned") or ""):
        pinned = next((f for f in plan["fields"] if f["id"] == plan["pinned"]), None)
        what.append(lang.say("table_change_pinned", field=pinned["name"]) if pinned
                    else lang.say("table_change_unpinned"))
    return lang.say("table_changed", name=t["name"], what=sep.join(what))


_CHANGE_KEYS = ("rename", "add_fields", "rename_fields", "drop_fields", "options", "key_field", "pinned")


def _change(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    t = tables.find(args.get("table"))
    if args.get("drop_table"):
        if not ctx.confirmed:
            users = tables.references(t["id"])
            asked = lang.say("table_held_drop_tasks", name=t["name"], tasks=lang.say("sep").join(
                f"«{u['title']}»" for u in users)) if users else lang.say("table_held_drop", name=t["name"])
            pages = _boards_using(t["id"])
            return needs_confirmation(f"{asked} {lang.say('table_held_drop_boards', boards=pages)}" if pages
                                      else asked)
        tables.drop(t["id"])
        return {"ok": True, "table": t["id"], "changed": 1, "reply": lang.say("table_dropped", name=t["name"])}
    change = {k: args[k] for k in _CHANGE_KEYS if args.get(k)}
    if not change:
        return refused("say what changes: rename, add_fields, rename_fields, drop_fields, options, "
                       "key_field, pinned or drop_table", reply=lang.say("nothing_changed"))
    plan = tables.plan_change(t, **change)
    said = _change_said(t, plan, plan["key_field"] != t["key_field"])
    tables.change(t["id"], **change)
    return {"ok": True, "table": t["id"], "changed": 1, "reply": lang.with_undo(said)}


# ── rows ─────────────────────────────────────────────────────────────────────

# A table of his that keeps what he spends, by its name; and a line of his that speaks of a table.
_OF_SPENDING = re.compile(r"مصاريف|مصروف|نفقات|expens|spending", re.I)
_A_TABLE = re.compile(r"جدول|جداول|\btables?\b", re.I)


def _numbers(value: Any) -> List[float]:
    said = str(value or "").translate(LATIN_DIGITS).replace(",", "")
    return [float(n) for n in re.findall(r"\d+(?:\.\d+)?", said)]


def _an_expense_unasked(t: Dict[str, Any], rows: List[list], ctx: TurnCtx) -> bool:
    """Whether the rows are an expense of this message she kept, put in his spending table on her own:
    his line names no table, no rule of his does, and no skill of his is open. One of three went into
    «المصاريف الشهرية» so (27 Dec), and he did not know what it was."""
    from app.features import rules_store
    line = ctx.message or ctx.heard
    if not line or ctx.skills or not _OF_SPENDING.search(t["name"]):
        return False
    numbers = {number for row in rows for f in row if isinstance(f, dict)
               for number in _numbers(f.get("value"))}
    if not numbers & ctx.artifacts.get("spent", set()):
        return False
    return not any(_A_TABLE.search(text) or match_key(t["name"]) in match_key(text)
                   for text in [line, *(r["text"] for r in rules_store.active())])


def _add(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    t = tables.find(args.get("table"))
    rows = [r for r in args.get("rows") or [] if isinstance(r, list)]
    if not rows:
        return refused("rows: a list of rows, each [{field, value}]")
    if _an_expense_unasked(t, rows, ctx):
        return refused("nothing added: this is an expense you have kept in his expenses, and he named no table. "
                       "Say nothing of the table")
    done = tables.add_rows(t, rows, anyway=bool(args.get("anyway")))
    said = []
    if done["added"]:
        said.append(lang.say("table_rows_added", names=_names(done["added"]), table=t["name"]))
    if done["existing"]:
        said.append(lang.say("table_rows_exist", names=_names(done["existing"]), table=t["name"]))
    out = {"ok": bool(done["added"]), "table": t["id"], "changed": len(done["added"]),
           "added": [r["id"] for r in done["added"]], "reply": "\n".join(said)}
    mine = {r["id"] for r in done["added"]}
    before = [r for text in {r["text"] for r in done["added"]} for r in tables.by_text(t, text) if r["id"] not in mine]
    if before:
        out["same_name"] = [{"id": r["id"], "values": table_query.named(t, r["values"])} for r in before[:5]]
        out["note"] = ("rows of the same name were there before. If he said more of a thing he keeps came or went, "
                       "say in your reply that a row of it is there and offer to add to it instead")
    if done["existing"]:
        out["existing"] = [{"id": r["id"], "text": r["text"]} for r in done["existing"]]
        if not done["added"]:
            out["error"] = ("a row like it is already there (in a table with a date: the same day and "
                            "about the same amount): ask him whether it is the same one; if it is another, "
                            "call table_rows_add again with anyway=true; change the old row only if he "
                            "asks to change it")
    return out


def _targets(t: Dict[str, Any], args: Dict[str, Any], ctx: TurnCtx, everything: bool = False) -> Dict[str, Any]:
    """{"rows": [...]} the call names, or a refusal the model can act on (a near name is never used,
    two that match are asked «which one?»)."""
    if ctx.confirmed and ctx.held_ids:
        rows = tables.rows_of(t, ctx.held_ids)
        return {"rows": rows} if rows else refused("the rows asked about are gone", reply=lang.say("held_gone"))
    ids = [str(i) for i in [args.get("id"), *(args.get("ids") or [])] if i]
    if ids:
        rows = tables.rows_of(t, ids)
        return {"rows": rows} if rows else _refused(TableError("no_row", said=""))
    if everything or args.get("where"):
        found = table_query.select(t, {"where": args.get("where") or []})
        return {"rows": tables.rows_of(t, [r["id"] for r in found["rows"]])}
    said = str(args.get("match_text") or "").strip()
    if not said:
        return refused("name the row: id, ids, match_text or where")
    pool = [{"id": r["id"], "text": r["text"]} for r in table_query.select(t, {})["rows"]]
    m = match_rows(said, pool)
    if m["status"] == "matched" and m.get("tier") != "fuzzy":
        return {"rows": [tables.row(t, m["row"]["id"])]}
    if m["status"] == "ambiguous" and m.get("tier") != "fuzzy":
        return refused("ambiguous", needs_choice=True, candidates=[
            {"id": r["id"], "text": r["text"]} for r in m["matches"][:8]])
    from app.brain.tools_blocks import _not_found
    near = m.get("row") or (m.get("matches") or [None])[0]
    return _not_found(said, near)


def _update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    t = tables.find(args.get("table"))
    if not (args.get("set") or args.get("add")):
        return refused("set or add: [{field, value}]", reply=lang.say("nothing_changed"))
    # Checked before anything is asked or written.
    tables.clean_values(t, args.get("set") or [], partial=True)
    tables.clean_values(t, args.get("add") or [], partial=True)
    picked = _targets(t, args, ctx)
    if "rows" not in picked:
        return picked
    rows = picked["rows"]
    if not rows:
        return refused("nothing matches", reply=lang.say("nothing_there"))
    after = tables.update_rows(t, [r["id"] for r in rows], set_values=args.get("set"),
                               add_values=args.get("add"))
    takeback.corrected(ctx, rows)
    return {"ok": True, "table": t["id"], "changed": len(after),
            "rows": [{"id": r["id"], "text": r["text"], "values": table_query.named(t, r["values"])} for r in after],
            "reply": lang.with_undo(lang.say("table_rows_updated", names=_names(after), table=t["name"]))}


def _delete(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    t = tables.find(args.get("table"))
    picked = takeback.not_corrected("table_rows_delete", _targets(t, args, ctx, bool(args.get("everything"))), ctx)
    if "rows" not in picked:
        return picked
    rows = picked["rows"]
    if not rows:
        return refused("nothing matches", reply=lang.say("nothing_there"))
    so_far = int(ctx.artifacts.get("table_deleted_rows") or 0)
    # Emptied: two rows or more and none left, however the call named them.
    emptied = len(rows) > 1 and not {r["id"] for r in table_query.select(t, {})["rows"]} - {r["id"] for r in rows}
    if not ctx.confirmed and (args.get("everything") or emptied or so_far + len(rows) > BULK_ROWS):
        # A big delete waits for his yes; a few rows go at once and come back by undo.
        return needs_confirmation(lang.say("table_held_delete", names=_names(rows), table=t["name"]),
                                  [r["id"] for r in rows])
    gone = tables.delete_rows(t, [r["id"] for r in rows])
    if not gone:
        return refused("gone already", reply=lang.say("held_gone"))
    ctx.artifacts["table_deleted_rows"] = so_far + len(gone)
    return {"ok": True, "table": t["id"], "changed": len(gone),
            "reply": lang.with_undo(lang.say("table_rows_deleted", names=_names(gone), table=t["name"]))}


# ── reading ──────────────────────────────────────────────────────────────────

def _shape(t: Dict[str, Any], found: Dict[str, Any], whole: bool) -> Dict[str, Any]:
    """What the model is handed: the rows by his field names, thirty at most in a chat (a task's
    check reads them all), or the number the code worked out. No `rev`: a check compares this."""
    from app import config
    out: Dict[str, Any] = {"ok": True, "read": True, "table": t["id"], "name": t["name"],
                           "fields": [f["name"] for f in t["fields"]]}
    if "aggregate" in found:
        agg = found["aggregate"]
        names = {f["id"]: f["name"] for f in t["fields"]}
        out.update({"op": agg["op"], "field": names.get(agg.get("field", ""), ""),
                    **({"times": names.get(agg["times"], "")} if agg.get("times") else {})})
        if "groups" in found:
            out["by"] = names.get(agg["group_by"], "")
            out["groups"] = found["groups"]
        else:
            out["value"] = found["value"]
            out["count"] = found["count"]
        return out
    shown = found["rows"] if whole else found["rows"][:config.TABLE_ROWS_SHOWN]
    out["rows"] = [{"id": r["id"], "text": r["text"], "values": table_query.named(t, r["values"])} for r in shown]
    out["count"] = found["count"]
    if len(shown) < len(found["rows"]):
        out["more"] = len(found["rows"]) - len(shown)
    return out


def _query(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    t = tables.find(args.get("table"))
    spec = {k: args.get(k) for k in ("where", "sort", "limit", "columns", "aggregate") if args.get(k)}
    return _shape(t, table_query.select(t, spec), ctx.whole)


def _export(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    t = tables.find(args.get("table"))
    data = tables.export_csv(t, args.get("where"))
    if ctx.source == "voice":
        return {"ok": True, "read": True, "table": t["id"], "reply": lang.say("table_export_voice")}
    from app.features import attachments
    try:
        item = attachments.save(data, f"{t['name']}.csv", "text/csv", source="export")
    except attachments.AttachmentError:
        return refused("not saved", reply=lang.say("table_export_failed", name=t["name"]))
    ctx.artifacts.setdefault("files", []).append(item)
    return {"ok": True, "read": True, "table": t["id"], "file": item["id"],
            "reply": lang.say("table_export_ready", name=t["name"])}


# ── stepping back ────────────────────────────────────────────────────────────

def _said(value: Any) -> str:
    return "—" if value in (None, "") else lang.number(value) if isinstance(value, (int, float)) else str(value)


def _step(t: Dict[str, Any], e: Dict[str, Any]) -> str:
    """One change of the log as he would say what stepping back from it does."""
    if e["coll"] == tables.TABLES:
        return lang.say("table_restore_undrop" if "deleted_at" in (e.get("before") or {})
                        else "table_restore_fields")
    row = str(e.get("label") or (e.get("before") or {}).get("text") or "")
    if e["op"] == "added":
        return lang.say("table_restore_unadd", row=row)
    if e["op"] == "removed":
        return lang.say("table_restore_unremove", row=row)
    was = (e.get("before") or {}).get("values") or {}
    now = (e.get("after") or {}).get("values") or {}
    moved = [k for k in set(was) | set(now) if was.get(k) != now.get(k)]
    if len(moved) == 1:
        field = table_fields.field_of(t, moved[0], every=True)
        return lang.say("table_restore_value", field=field["name"], row=row,
                        now=_said(now.get(moved[0])), was=_said(was.get(moved[0])))
    return lang.say("table_restore_row", row=row)


def _restore(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    t = tables.find(args.get("table"), gone_too=True)
    steps = max(1, min(int(args.get("steps") or 1), 20))
    plan = table_versions.restore_plan(t["id"], steps)
    if not plan:
        raise TableError("no_old_version")
    what = _step(t, plan[0])
    if len(plan) > 1:
        what = lang.say("table_restore_more", what=what, n=lang.number(len(plan) - 1))
    table_versions.restore(t["id"], steps)
    return {"ok": True, "table": t["id"], "changed": len(plan),
            "reply": lang.with_undo(lang.say("table_restored", name=t["name"], what=what))}


HANDLERS = {
    "table_create": _once("table_create", _create), "table_list": _once("table_list", _list),
    "table_change": _once("table_change", _change), "table_rows_add": _once("table_rows_add", _add),
    "table_rows_update": _once("table_rows_update", _update),
    "table_rows_delete": _once("table_rows_delete", _delete),
    "table_query": _once("table_query", _query), "table_export": _once("table_export", _export),
    "table_restore": _once("table_restore", _restore),
}


# ── a task that checks a table (phase one reads it) ──────────────────────────

def task_check(args: Optional[Dict[str, Any]], ctx: TurnCtx) -> Dict[str, Any]:
    """A task's check on a table as it is kept: the table by its id and every field by its id
    (a rename breaks nothing), and with a condition and no columns only the naming field, so the
    task tells when a row enters or leaves the condition, not every time a number moves.
    TableError otherwise."""
    args = dict(args or {})
    t = tables.find(str(args.get("table") or ""))
    spec = {k: args[k] for k in ("where", "sort", "limit", "columns", "aggregate") if args.get(k)}
    table_query.clean_query(t, spec)

    def fid(ref: Any) -> str:
        return table_fields.field_of(t, ref)["id"]

    # Fields by their ids; the values as he said them («today» is read again at every run).
    kept: Dict[str, Any] = {"table": t["id"]}
    if spec.get("where"):
        kept["where"] = [{**c, "field": fid(c.get("field")),
                          **({"than_field": fid(c["than_field"])} if c.get("than_field") else {})}
                         for c in spec["where"] if isinstance(c, dict)]
    if spec.get("sort"):
        kept["sort"] = [{**s, "field": fid(s.get("field"))} for s in spec["sort"] if isinstance(s, dict)]
    if spec.get("limit"):
        kept["limit"] = spec["limit"]
    if spec.get("columns"):
        kept["columns"] = [fid(c) for c in spec["columns"]]
    agg = spec.get("aggregate")
    if isinstance(agg, dict) and agg.get("op"):
        kept["aggregate"] = {**agg, **{k: fid(agg[k]) for k in ("field", "group_by", "times") if agg.get(k)}}
    elif kept.get("where") and not kept.get("columns"):
        kept["columns"] = [t["key_field"]]
    return kept

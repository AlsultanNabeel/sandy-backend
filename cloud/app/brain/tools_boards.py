"""The page tools (phase four, `board` in the code): make a page from talk, list them, change one
by operations, step it back, delete it; on `blocks/boards.py`. Offered and answering only for an
account with both the `boards` and the `tables` switch on.

Everything here can be taken back, so it is done at once and said by the code with how to undo it
(«تراجعي»), never asked first (owner, 8 Dec 2026). A piece reaches the model as one flat object
with every key optional (Gemini takes no `oneOf`); `from_flat` puts it in the page's own shape
and `board_spec.clean_spec` refuses a key that is not its kind's. A change names the pieces it
touches by id: the model never sends the whole page again. The same call twice in a turn runs
once (`ctx.artifacts["board_calls"]`).
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping

from app.blocks import board_spec, boards
from app.blocks.boards import BoardError
from app.blocks.table_fields import TableError
from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.brain.tools_tables import _WHERE

_S = {"type": "string"}
_PIECE = {"type": "object", "description": (
    "قطعة. type: heading (text, level) · text (text، أو task) · stat (table+op+field+where، أو spending؛ "
    "times: حقل رقم تاني بينضرب بـ field بكل صف قبل الجمع؛ unit، alert_op+alert_value) · table (table, where, sort, limit, columns؛ زر جنب كل صف: label+tool+args "
    "مع id=\"{row}\") · list (table+where+sort+detail، أو task؛ tone warning، empty) · chart (style line|bar، "
    "table+x+y+op، أو spending+by) · rating (table+field) · button (label, tool, args)."),
    "properties": {
        "id": {**_S, "description": "رقم القطعة (p1…) للتعديل"},
        "type": {"type": "string", "enum": list(boards.PIECES)}, "title": _S, "text": _S,
        "level": {"type": "integer"}, "table": {**_S, "description": "اسم الجدول"}, "where": _WHERE,
        "sort": {"type": "array", "items": {"type": "object", "properties": {
            "field": _S, "desc": {"type": "boolean"}}, "required": ["field"]}},
        "limit": {"type": "integer"}, "columns": {"type": "array", "items": _S},
        "op": {"type": "string", "enum": ["count", "sum", "avg", "min", "max", "none"]},
        "field": _S, "times": {**_S, "description": "حقل رقم بينضرب بـ field بكل صف (stat)"}, "x": _S, "y": _S, "style": {"type": "string", "enum": ["line", "bar", "normal", "prominent"]},
        "unit": _S, "alert_op": {"type": "string", "enum": ["lt", "lte", "gt", "gte", "eq", "ne"]},
        "alert_value": {"type": "number"}, "task": {**_S, "description": "اسم المهمة"},
        "show": {"type": "string", "enum": ["last", "recent"]}, "detail": _S,
        "tone": {"type": "string", "enum": ["normal", "warning"]}, "empty": _S,
        "spending": {"type": "boolean", "description": "مصاريفه"},
        "by": {"type": "string", "enum": ["category", "day"]},
        "period": {"type": "string", "enum": ["today", "week", "month", "last_month", "year"]},
        "label": _S, "tool": {"type": "string", "enum": list(boards.BUTTON_TOOLS)},
        "args": {"type": "array", "description": "مدخلات الأداة؛ قائمة أو كائن value بـ JSON", "items": {
            "type": "object", "properties": {"name": _S, "value": _S}, "required": ["name", "value"]}}}}
_BOARD = {**_S, "description": "اسم الصفحة أو رقمها"}

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "board_create",
     "description": ("اعملي صفحة بالتطبيق («صفحة»، «شاشة»، «لوحة»، dashboard) من قطع مربوطة بجداوله أو "
                     "بنتايج مهمة أو بمصاريفه؛ بتنعمل هلّق، ما تسألي قبل. سؤال عن رقم مش صفحة."),
     "parameters": {"type": "object", "properties": {
         "title": _S, "icon": {"type": "string", "enum": list(boards.BOARD_ICONS)},
         "pieces": {"type": "array", "items": _PIECE}}, "required": ["title", "pieces"]}},
    {"name": "board_list", "description": ("صفحاته؛ مع board: قطعها بأرقامها ومصادرها؛ مع version: شو كان "
                                             "بنسخة قديمة («فرجيني النسخة القديمة قبل ما ترجعيها»)؛ deleted: المحذوفة اللي لسا بترجع."),
     "parameters": {"type": "object", "properties": {"board": _BOARD, "version": {"type": "integer"},
                                                     "deleted": {"type": "boolean"}},
                    "required": []}},
    {"name": "board_change",
     "description": ("عدّلي صفحة: rename، icon، add قطع (بعد after)، change قطعة كاملة برقمها، drop أرقام، "
                     "move [{id, after}]. «لا، بلا الرسم» بعد ما عملتيها = drop."),
     "parameters": {"type": "object", "properties": {
         "board": _BOARD, "rename": _S, "icon": {"type": "string", "enum": list(boards.BOARD_ICONS)},
         "add": {"type": "array", "items": _PIECE}, "after": {**_S, "description": "رقم القطعة اللي بعدها"},
         "change": {"type": "array", "items": _PIECE},
         "drop": {"type": "array", "items": _S},
         "move": {"type": "array", "items": {"type": "object", "properties": {
             "id": _S, "after": {**_S, "description": "رقم القطعة، أو فاضي لأول الصفحة"}}, "required": ["id"]}}},
         "required": ["board"]}},
    {"name": "board_restore",
     "description": "رجّعي صفحة لنسخة سابقة («رجّعي النسخة السابقة»)، أو صفحة انحذفت.",
     "parameters": {"type": "object", "properties": {
         "board": _BOARD, "steps": {"type": "integer"}, "to_version": {"type": "integer"}},
         "required": ["board"]}},
    {"name": "board_delete", "description": "احذفي صفحة (بترجع بالتراجع).",
     "parameters": {"type": "object", "properties": {"board": _BOARD}, "required": ["board"]}},
]


def offered(user_id: str) -> bool:
    """A page without tables is only words and task results: not this phase's aim."""
    from app.utils import flags
    return flags.on(boards.SWITCH, user_id) and flags.on("tables", user_id)


# ── a flat piece in the page's own shape ─────────────────────────────────────

_SOURCE = {"table": ("table", "where", "sort", "limit", "columns"), "task": ("task", "show", "limit"),
           "spending": ("spending", "by", "period")}


def from_flat(flat: Any) -> Any:
    """The model's flat piece as the page's piece: its source keys under `source`, a stat's `op` and
    `field` as its aggregate, an alert's two keys as one, a table's button as its row's button. A
    key its kind has no place for stays where it is, for `clean_spec` to refuse."""
    if not isinstance(flat, Mapping):
        return flat
    left = {k: v for k, v in flat.items() if not board_spec._blank(v)}
    kind = left.get("type")
    out: Dict[str, Any] = {k: left.pop(k) for k in ("id", "type", "title") if k in left}
    if kind in ("heading", "button") or (kind == "text" and "task" not in left):
        return {**out, **left}
    reads = "table" if "table" in left else "task" if "task" in left else "spending" if "spending" in left else ""
    src: Dict[str, Any] = {k: left.pop(k) for k in _SOURCE.get(reads, ()) if k in left}
    if kind == "stat" and reads == "table" and "op" in left:
        src["aggregate"] = {"op": left.pop("op"), **{k: left.pop(k) for k in ("field", "times") if k in left}}
    if kind == "chart":
        src.update({k: left.pop(k) for k in ("x", "y", "op") if k in left})
    if kind == "rating" and "field" in left:
        src["field"] = left.pop("field")
    if kind == "stat" and ("alert_op" in left or "alert_value" in left):
        out["alert"] = {"op": left.pop("alert_op", None), "value": left.pop("alert_value", None)}
    if kind == "table" and ("tool" in left or "label" in left):
        out["row_button"] = {k: left.pop(k) for k in ("label", "tool", "args") if k in left}
        if left.get("style") in ("normal", "prominent"):
            out["row_button"]["style"] = left.pop("style")
    return {**out, **({"source": src} if src else {}), **left}


# ── saying what was done ─────────────────────────────────────────────────────

def _said(p: Mapping[str, Any]) -> str:
    kind = boards.piece_said(p.get("type", ""))
    title = p.get("title") or p.get("label") or ""
    return lang.say("board_piece_named", kind=kind, title=title) if title else kind


def _pieces(pieces: List[Mapping[str, Any]]) -> str:
    return lang.say("sep").join(_said(p) for p in pieces)


def _made(ctx: TurnCtx, board: Mapping[str, Any]) -> None:
    """The page under her reply: the app's «open the page»."""
    shown = ctx.artifacts.setdefault("boards", [])
    if all(b["id"] != board["id"] for b in shown):
        shown.append({"id": board["id"], "title": board["title"]})


def _out(board: Mapping[str, Any], reply: str, **extra: Any) -> Dict[str, Any]:
    return {"ok": True, "board": board["id"], "version": board.get("current"), "changed": 1,
            "url": f"sandy://boards/{board['id']}", "reply": lang.with_undo(reply), **extra}


def _once(name: str, fn):
    """Run once per turn for the same call; a page read again after a change is another one."""
    def run(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
        if not offered(ctx.user_id):
            return refused("pages are not on for this account", reply=lang.say("board_not_on"))
        since = sum(n != "board_list" for n in ctx.worked) if name == "board_list" else 0
        key = json.dumps([name, args, since], sort_keys=True, ensure_ascii=False, default=str)
        done = ctx.artifacts.setdefault("board_calls", {})
        if key in done:
            return done[key]
        try:
            result = fn(args, ctx)
        except TableError as exc:   # a page's refusal (`BoardError`) or a table's
            result = refused(exc.code, refused=exc.kind, reply=exc.message())
        done[key] = result
        return result
    return run


# ── the tools ────────────────────────────────────────────────────────────────

def _create(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    pieces = args.get("pieces")
    raw = {"title": args.get("title"), "icon": args.get("icon"),
           "pieces": [from_flat(p) for p in pieces] if isinstance(pieces, list) else pieces}
    board = boards.create(raw, language=lang.current())
    _made(ctx, board)
    if not board["spec"]["pieces"]:
        return _out(board, lang.say("board_made_empty", title=board["title"]))
    return _out(board, lang.say("board_made", title=board["title"], pieces=_pieces(board["spec"]["pieces"])))


def _list(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    if args.get("deleted") is True:
        gone = [{"id": b["id"], "title": b["title"], "gone_for_good_at": b["expire_at"].isoformat()}
                for b in boards.deleted()]
        return {"ok": True, "read": True, "boards": gone,
                **({} if gone else {"reply": lang.say("board_deleted_none")})}
    if args.get("board"):
        b = boards.find(args["board"])
        if args.get("version") and args["version"] != b["current"]:
            old = boards.version(b["id"], args["version"])
            if old is None:
                raise BoardError("no_old_version", n=min((v["version"] for v in boards.versions(b["id"])), default=1))
            return {"ok": True, "read": True, "board": b["id"], "title": old["title"], "version": old["version"],
                    "current": b["current"], "pieces": board_spec.named(old["spec"])["pieces"]}
        return {"ok": True, "read": True, "board": b["id"], "title": b["title"], "version": b["current"],
                "pieces": board_spec.named(b["spec"])["pieces"]}
    found = boards.all_boards()
    if not found:
        return {"ok": True, "read": True, "boards": [], "reply": lang.say("board_list_none")}
    return {"ok": True, "read": True, "boards": [
        {"id": b["id"], "title": b["title"], "pieces": len(b["spec"]["pieces"])} for b in found]}


def _piece_at(pieces: List[Dict[str, Any]], ref: Any) -> int:
    said = str(ref or "").strip()
    for n, p in enumerate(pieces):
        if p.get("id") == said:
            return n
    m = [n for n, p in enumerate(pieces) if said and boards.match_key(str(p.get("title") or p.get("label") or ""))
         == boards.match_key(said)]
    if len(m) == 1:
        return m[0]
    raise BoardError("no_piece", piece=said[:40])


def _after(pieces: List[Dict[str, Any]], ref: Any) -> int:
    """Where a piece goes after ``ref`` (its id or title); at the top when blank."""
    return 0 if board_spec._blank(ref) else _piece_at(pieces, ref) + 1


def _change(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    b = boards.find(args.get("board"))
    spec = dict(b["spec"])
    pieces = [dict(p) for p in spec["pieces"]]
    what: List[str] = []
    title = spec["title"]
    if not board_spec._blank(args.get("rename")):
        title = args["rename"]
        what.append(lang.say("board_change_rename", new=str(title).strip()))
    icon = spec.get("icon")
    if not board_spec._blank(args.get("icon")) and args["icon"] != icon:
        icon = args["icon"]
        what.append(lang.say("board_change_icon"))
    changed = []
    for flat in args.get("change") or []:
        piece = from_flat(flat)
        at = _piece_at(pieces, (piece or {}).get("id") if isinstance(piece, Mapping) else None)
        pieces[at] = {**piece, "id": pieces[at]["id"]}
        changed.append(pieces[at])
    dropped = []
    for ref in args.get("drop") or []:
        dropped.append(pieces.pop(_piece_at(pieces, ref)))
    for mv in args.get("move") or []:
        if not isinstance(mv, Mapping):
            raise BoardError("bad_value", part="move", piece=lang.say("board_piece_page"))
        moving = pieces.pop(_piece_at(pieces, mv.get("id")))
        pieces.insert(_after(pieces, mv.get("after")), moving)
    if args.get("move"):
        what.append(lang.say("board_change_move"))
    added = [from_flat(p) for p in args.get("add") or []]
    for p in added:
        if isinstance(p, dict):
            p.pop("id", None)   # a new piece is given its number by the page
    at = _after(pieces, args.get("after")) if not board_spec._blank(args.get("after")) else len(pieces)
    pieces[at:at] = added
    if not (what or changed or dropped or added):
        return refused("say what changes: rename, icon, add, change, drop or move", reply=lang.say("nothing_changed"))
    after, _ = boards.save(b["id"], {"schema": boards.SCHEMA, "title": title, "icon": icon, "pieces": pieces})
    new_ids = {p["id"] for p in spec["pieces"]}
    made = [p for p in after["spec"]["pieces"] if p["id"] not in new_ids]
    edited = [p for p in after["spec"]["pieces"] if p["id"] in {c["id"] for c in changed}]
    what += [lang.say("board_change_add", pieces=_pieces(made))] if made else []
    what += [lang.say("board_change_edit", pieces=_pieces(edited))] if edited else []
    what += [lang.say("board_change_drop", pieces=_pieces(dropped))] if dropped else []
    _made(ctx, after)
    return _out(after, lang.say("board_changed_done", title=after["title"], what=lang.say("sep").join(what)))


def _restore(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    b = boards.find(args.get("board"), gone_too=True)
    if b.get("deleted_at"):
        back = boards.undelete(b["id"])
        _made(ctx, back)
        return _out(back, lang.say("board_undeleted", title=back["title"]))
    to = args.get("to_version")
    after, n, broken = boards.restore(b["id"], int(args.get("steps") or 1), to)
    said = lang.say("board_restored", title=after["title"], n=lang.number(n))
    if broken:
        gone = [p for p in after["spec"]["pieces"] if p["id"] in {x["id"] for x in broken}]
        said += " " + lang.say("board_restored_broken", pieces=_pieces(gone))
    _made(ctx, after)
    return _out(after, said, restored_from=n)


def _delete(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    b = boards.find(args.get("board"))
    boards.remove(b["id"])
    return _out(b, lang.say("board_deleted", title=b["title"]))


HANDLERS = {
    "board_create": _once("board_create", _create), "board_list": _once("board_list", _list),
    "board_change": _once("board_change", _change), "board_restore": _once("board_restore", _restore),
    "board_delete": _once("board_delete", _delete),
}

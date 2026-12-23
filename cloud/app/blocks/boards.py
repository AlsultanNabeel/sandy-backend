"""HIS PAGES (phase four, `board` in the code, «صفحة» / "page" to him; owner, 8 Dec 2026): Sandy
describes a page in words, this module checks the description and keeps it, and the app draws it
from pieces it already has. No code ever reaches the app: a page is data.

  sandy_boards          {_id, user_id, title, name_key, icon, spec, current, next_version,
                         next_piece, sources, rev, lang, created_at, updated_at, deleted_at,
                         expire_at}
  sandy_board_versions  {_id "<board>:<n>", user_id, board, version, title, icon, spec, reason
                         new|edit|restore|screen, restored_from?, at, expire_at?}
  sandy_board_presses   {_id the app's press id, user_id, board, version, piece, row, state
                         running|done|held|yes|no|let_go|refused, tool, args, ids, summary,
                         outcome, turn, at, expire_at}

A page keeps no numbers: every piece names its source (one of his tables, a task's results, or
his spending) and `resolve` works each one out when the page is opened, with the same functions
the chat asks (`tables.select`), so a number on a page is the chat's number. The description is
kept by ids (a table's, a field's) and shown by names, so a rename breaks no page.

Every description goes through `clean_spec`: the tools, the routes and a step back alike. A key it
does not know, a piece it does not know, a value of the wrong type, a binding that does not hold
and a button outside `BUTTON_TOOLS` are refused, and nothing is written. The board's row changes
only through `_base.write` (its event, the turn's journal, the undo log); every write is a new
version (`sandy_board_versions`, written in the same transaction), and an undo puts the row back
without ever giving a version number again (`undo_before`). Nothing here names a field of work.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError, PyMongoError

from app import config
from app.blocks import _base, tables
from app.blocks.tables import TableError
from app.brain.matching import match_key, match_rows

logger = logging.getLogger(__name__)

BOARDS, VERSIONS, PRESSES = _base.BOARDS, "sandy_board_versions", "sandy_board_presses"
SWITCH = "boards"
SCHEMA = 1
KEEP_DAYS = 7
HOLD_S = 300
PRESS_DAYS = 1
READ_MS = 3000

PIECES = ("heading", "text", "stat", "table", "list", "chart", "rating", "button")
BOARD_ICONS = ("square.grid.2x2", "shippingbox", "cart", "person.2", "briefcase", "book",
               "graduationcap", "chart.bar", "chart.line.uptrend.xyaxis", "list.bullet",
               "checklist", "calendar", "clock", "star", "heart", "house", "dollarsign.circle",
               "creditcard", "bell", "tag")
# What a button may call (owner's decision 3): rows, lists, the log, a reminder and his devices.
# The browser, a search, an image and any change of shape are asked for in words.
BUTTON_TOOLS = ("table_rows_update", "table_rows_add", "table_rows_delete", "list_add",
                "list_update", "remember", "schedule", "device_control", "scene_apply",
                "room_restore")
ROW = "{row}"

_PAGE_KEYS = ("schema", "title", "icon", "pieces")
_COMMON = ("id", "type", "title")
_PIECE_KEYS = {
    "heading": ("text", "level"), "text": ("text", "source"), "stat": ("source", "unit", "alert"),
    "table": ("source", "row_button"), "list": ("source", "detail", "tone", "empty"),
    "chart": ("style", "source"), "rating": ("source",), "button": ("label", "tool", "args", "style"),
}
_ALL_PIECE_KEYS = frozenset(_COMMON) | {k for v in _PIECE_KEYS.values() for k in v}
# The keys of a source by what it reads.
_SOURCE_KEYS = {
    ("stat", "table"): ("table", "where", "aggregate"), ("stat", "spending"): ("spending", "period"),
    ("table", "table"): ("table", "where", "sort", "limit", "columns"),
    ("list", "table"): ("table", "where", "sort", "limit"), ("list", "task"): ("task", "show", "limit"),
    ("chart", "table"): ("table", "where", "x", "y", "op"),
    ("chart", "spending"): ("spending", "by", "period"),
    ("rating", "table"): ("table", "where", "field"), ("text", "task"): ("task", "show"),
}
_ALL_SOURCE_KEYS = frozenset(k for v in _SOURCE_KEYS.values() for k in v)
_COND_KEYS = ("field", "op", "value", "to", "than_field")
_BUTTON_KEYS = ("label", "tool", "args", "style")
_CHART_OPS = ("sum", "avg", "count", "min", "max", "none")
_ALERT_OPS = ("lt", "lte", "gt", "gte", "eq", "ne")
_SPENDING_PERIODS = ("today", "week", "month", "last_month", "year")
_PIECE_ID = re.compile(r"^p([1-9]\d{0,3})$")


class BoardError(TableError):
    """Refused, with its phrase (`board_<code>`, both languages) and its slots. A kind of
    `TableError`, so what an undo refuses is answered where his tables' refusals are."""

    KINDS = {"bad_piece": "bad_piece", "bad_key": "bad_key", "missing_key": "bad_key",
             "bad_value": "bad_key", "too_long": "bad_key", "schema": "bad_key",
             "bad_icon": "bad_key", "row_outside": "bad_key",
             "no_table": "bad_binding", "bad_field": "bad_binding", "bad_binding": "bad_binding",
             "no_task": "bad_binding", "bad_rating_field": "bad_binding",
             "bad_tool": "bad_tool", "bad_arg": "bad_tool", "arg_missing": "bad_tool",
             "limit_pieces": "limit", "limit_boards": "limit", "limit_buttons": "limit",
             "limit_size": "limit", "limit_sources": "limit",
             "exists": "exists", "missing": "not_found", "no_piece": "not_found",
             "no_old_version": "not_found", "changed": "changed", "row_gone": "not_found",
             "busy": "busy", "not_a_button": "bad_key", "button_off": "bad_tool"}

    @property
    def kind(self) -> str:
        return self.KINDS.get(self.code, "bad_key")

    def message(self) -> str:
        from app.brain import lang
        # Its numbers in the digits of the language it is said in.
        slots = {k: lang.number(v) if isinstance(v, int) and not isinstance(v, bool) else v
                 for k, v in self.slots.items()}
        if self.code == "bad_piece":    # the kinds it knows, in the language it is said in
            slots["types"] = lang.say("sep").join(piece_said(p) for p in PIECES)
        return lang.say(f"board_{self.code}", **slots)


def _say(key: str, **slots: Any) -> str:
    from app.brain import lang
    return lang.say(key, **slots)


def piece_said(kind: str) -> str:
    """A piece's kind as he would name it: «جدول», "chart"."""
    return _say(f"board_piece_{kind}") if kind in PIECES else str(kind)


def init_boards(mongo_db) -> None:
    """The indexes, his own data first; a page's title is his once among his live pages."""
    if mongo_db is None:
        return
    for coll, keys, opts in (
            (BOARDS, [("user_id", 1), ("name_key", 1)],
             {"unique": True, "partialFilterExpression": {"name_key": {"$type": "string"}}}),
            (BOARDS, [("expire_at", 1)], {"expireAfterSeconds": 0}),
            (VERSIONS, [("user_id", 1), ("board", 1), ("version", -1)], {}),
            (VERSIONS, [("expire_at", 1)], {"expireAfterSeconds": 0}),
            (PRESSES, [("expire_at", 1)], {"expireAfterSeconds": 0})):
        try:
            mongo_db[coll].create_index(keys, background=True, **opts)
        except PyMongoError as exc:  # one index never stops the boot
            logger.warning("[boards] index %s on %s skipped: %s", keys, coll, exc)


def _coll(name: str):
    return _base.coll(name)


# ── checking a description ───────────────────────────────────────────────────

def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value in ([], {})


def _keys(raw: Any, allowed: Iterable[str], known: Iterable[str], piece: str) -> Dict[str, Any]:
    """The allowed keys of ``raw`` that carry something. A blank value on a key known elsewhere
    (the model fills every optional field) goes quietly; any other key is refused."""
    if not isinstance(raw, Mapping):
        raise BoardError("bad_value", part=piece, piece=piece)
    allowed, known = set(allowed), set(known)
    out: Dict[str, Any] = {}
    for k, v in raw.items():
        if k in allowed:
            if not _blank(v):
                out[k] = v
        elif not (k in known and _blank(v)):
            raise BoardError("bad_key", part=str(k)[:40], piece=piece)
    return out


def _need(found: Mapping[str, Any], key: str, piece: str) -> Any:
    if key not in found:
        raise BoardError("missing_key", part=key, piece=piece)
    return found[key]


def _text(value: Any, key: str, piece: str, most: int) -> str:
    if not isinstance(value, str):
        raise BoardError("bad_value", part=key, piece=piece)
    text = value.strip()
    if len(text) > most:
        raise BoardError("too_long", part=key, piece=piece, n=most)
    return text


def _one_of(value: Any, choices: Iterable[str], key: str, piece: str) -> str:
    if not isinstance(value, str) or value.strip().lower() not in choices:
        raise BoardError("bad_value", part=key, piece=piece)
    return value.strip().lower()


def _int(value: Any, key: str, piece: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise BoardError("bad_value", part=key, piece=piece)
    return value


def _number(value: Any, key: str, piece: str) -> Any:
    if isinstance(value, bool):
        raise BoardError("bad_value", part=key, piece=piece)
    if isinstance(value, (int, float)):
        return value
    try:
        out = float(str(value).strip())
    except ValueError:
        raise BoardError("bad_value", part=key, piece=piece) from None
    return int(out) if out.is_integer() else out


def _find_table(ref: Any, piece: str) -> Dict[str, Any]:
    if not isinstance(ref, str):
        raise BoardError("bad_value", part="table", piece=piece)
    try:
        return tables.find(ref)
    except TableError as exc:
        if exc.code == "missing":
            raise BoardError("no_table", table=ref.strip()[:60], tables=exc.slots.get("tables", "")) from None
        raise


def _field_id(t: Mapping[str, Any], ref: Any, key: str, piece: str) -> str:
    if not isinstance(ref, str):
        raise BoardError("bad_value", part=key, piece=piece)
    try:
        return tables.field_of(t, ref)["id"]
    except TableError as exc:
        raise BoardError("bad_binding", piece=piece, why=exc.message()) from None


def _bound(t: Mapping[str, Any], spec: Dict[str, Any], piece: str) -> None:
    """The table's own check of a query (`clean_query`): what it refuses, the page refuses."""
    try:
        tables.clean_query(t, spec)
    except TableError as exc:
        if isinstance(exc, BoardError):
            raise
        raise BoardError("bad_binding", piece=piece, why=exc.message()) from None


def _where(t: Mapping[str, Any], raw: Any, piece: str) -> List[Dict[str, Any]]:
    """Conditions kept as he said their values, every field by its id: «today» or «week» is read
    again each time the page opens."""
    if not isinstance(raw, list):
        raise BoardError("bad_value", part="where", piece=piece)
    out = []
    for cond in raw:
        c = _keys(cond, _COND_KEYS, _COND_KEYS, piece)
        kept: Dict[str, Any] = {"field": _field_id(t, _need(c, "field", piece), "field", piece)}
        if "op" in c:
            kept["op"] = _one_of(c["op"], tables.OPS, "op", piece)
        for k in ("value", "to"):
            if k in c:
                v = c[k]
                if isinstance(v, list):
                    if not all(isinstance(x, (str, int, float)) and not isinstance(x, bool) for x in v):
                        raise BoardError("bad_value", part=k, piece=piece)
                elif isinstance(v, bool) or not isinstance(v, (str, int, float)):
                    raise BoardError("bad_value", part=k, piece=piece)
                kept[k] = v
        if "than_field" in c:
            kept["than_field"] = _field_id(t, c["than_field"], "than_field", piece)
        out.append(kept)
    return out


def _table_source(src: Dict[str, Any], kind: str, piece: str) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """A source on one of his tables, by ids, checked by the table's own query check."""
    t = _find_table(src["table"], piece)
    kept: Dict[str, Any] = {"table": t["id"]}
    if "where" in src:
        kept["where"] = _where(t, src["where"], piece)
    if "sort" in src:
        if not isinstance(src["sort"], list):
            raise BoardError("bad_value", part="sort", piece=piece)
        kept["sort"] = []
        for s in src["sort"]:
            s = {"field": s} if isinstance(s, str) else _keys(s, ("field", "desc"), ("field", "desc"), piece)
            if "desc" in s and not isinstance(s["desc"], bool):
                raise BoardError("bad_value", part="desc", piece=piece)
            kept["sort"].append({"field": _field_id(t, _need(s, "field", piece), "sort", piece),
                                 "desc": bool(s.get("desc"))})
    if "limit" in src:
        kept["limit"] = _int(src["limit"], "limit", piece, 1, config.TABLE_ROWS_MAX)
    if "columns" in src:
        if not isinstance(src["columns"], list):
            raise BoardError("bad_value", part="columns", piece=piece)
        kept["columns"] = list(dict.fromkeys(_field_id(t, c, "columns", piece) for c in src["columns"]))
    if kind == "stat":
        agg = _keys(_need(src, "aggregate", piece), ("op", "field", "times"), ("op", "field", "times"), piece)
        op = _one_of(_need(agg, "op", piece), tables.AGGREGATES, "op", piece)
        kept["aggregate"] = {"op": op, **{k: _field_id(t, agg[k], k, piece) for k in ("field", "times")
                                          if k in agg}}
    if kind == "chart":
        x = tables.field_of(t, _field_id(t, _need(src, "x", piece), "x", piece))
        op = _one_of(_need(src, "op", piece), _CHART_OPS, "op", piece)
        kept.update(x=x["id"], op=op)
        if "y" in src:
            y = tables.field_of(t, _field_id(t, src["y"], "y", piece))
            if y["type"] not in ("number", "rating"):
                raise BoardError("bad_field", field=y["name"], type=tables.type_name(y["type"]))
            kept["y"] = y["id"]
        elif op != "count":
            raise BoardError("missing_key", part="y", piece=piece)
    if kind == "rating":
        f = tables.field_of(t, _field_id(t, _need(src, "field", piece), "field", piece))
        if f["type"] != "rating":
            raise BoardError("bad_rating_field", field=f["name"], type=tables.type_name(f["type"]))
        kept["field"] = f["id"]
    _bound(t, _query_of(kept), piece)
    return kept, t


def _query_of(src: Mapping[str, Any]) -> Dict[str, Any]:
    """A kept source as the table's query (`clean_query`): a chart's x and y as its grouping."""
    spec = {k: src[k] for k in ("where", "sort", "limit", "columns", "aggregate") if k in src}
    if "x" in src:
        if src.get("op") == "none":
            spec["sort"] = [{"field": src["x"], "desc": False}]
        else:
            spec["aggregate"] = {"op": src["op"], "group_by": src["x"],
                                 **({"field": src["y"]} if src.get("y") else {})}
    return spec


def _find_task(ref: Any, piece: str) -> Dict[str, Any]:
    from app.blocks import tasks
    if not isinstance(ref, str) or not ref.strip():
        raise BoardError("bad_value", part="task", piece=piece)
    said = ref.strip()
    found = tasks.get(said) if re.fullmatch(r"[0-9a-f]{32}", said) else None
    if found is None:
        pool = [{"id": t["id"], "text": t.get("text", "")} for t in tasks.running()]
        m = match_rows(said, pool)
        if m["status"] == "matched" and m.get("tier") != "fuzzy":
            found = tasks.get(m["row"]["id"])
    if found is None:
        raise BoardError("no_task", task=said[:60])
    return found


def _source(raw: Any, kind: str, piece: str) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise BoardError("bad_value", part="source", piece=piece)
    what = ("table" if not _blank(raw.get("table")) else "task" if not _blank(raw.get("task"))
            else "spending" if not _blank(raw.get("spending")) else "")
    allowed = _SOURCE_KEYS.get((kind, what))
    if allowed is None:
        raise BoardError("missing_key", part="source", piece=piece)
    src = _keys(raw, allowed, _ALL_SOURCE_KEYS, piece)
    if what == "table":
        return _table_source(src, kind, piece)[0]
    if what == "task":
        task = _find_task(src["task"], piece)
        show = "last" if kind == "text" else "recent"
        if "show" in src and _one_of(src["show"], (show,), "show", piece) != show:
            raise BoardError("bad_value", part="show", piece=piece)
        out: Dict[str, Any] = {"task": task["id"], "show": show}
        if "limit" in src:
            out["limit"] = _int(src["limit"], "limit", piece, 1, config.BOARD_LIST_ITEMS)
        return out
    if src.get("spending") is not True:
        raise BoardError("bad_value", part="spending", piece=piece)
    out = {"spending": True, "period": _one_of(src.get("period", "month"), _SPENDING_PERIODS, "period", piece)}
    if kind == "chart":
        out["by"] = _one_of(_need(src, "by", piece), ("category", "day"), "by", piece)
    return out


def _tool_schema(tool: str) -> Tuple[Dict[str, Any], List[str]]:
    from app.brain import tools as T
    from app.brain import tools_tables as TB
    spec = next(s for s in [*T._schemas(), *TB.SCHEMAS] if s["name"] == tool)
    params = spec["parameters"]
    return dict(params.get("properties") or {}), list(params.get("required") or [])


def _typed(prop: Mapping[str, Any], value: Any) -> Any:
    """``value`` as the tool's own schema types it, or ValueError."""
    kind = prop.get("type")
    if kind in ("array", "object") and isinstance(value, str):
        value = json.loads(value)
    if kind == "string":
        if isinstance(value, bool) or not isinstance(value, (str, int, float)):
            raise ValueError
        value = str(value).strip()
        if len(value) > config.BOARD_TEXT_CHARS:
            raise ValueError
    elif kind == "integer":
        if isinstance(value, str) and re.fullmatch(r"[+-]?\d{1,9}", value.strip()):
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError
    elif kind == "number":
        if isinstance(value, str):
            value = float(value.strip())
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError
    elif kind == "boolean":
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            value = value.strip().lower() == "true"
        if not isinstance(value, bool):
            raise ValueError
    elif kind == "array" and not isinstance(value, list):
        raise ValueError
    elif kind == "object" and not isinstance(value, dict):
        raise ValueError
    if prop.get("enum") and value not in prop["enum"]:
        raise ValueError
    return value


def _pairs(t: Mapping[str, Any], raw: Any, piece: str, name: str) -> List[Dict[str, Any]]:
    """[{field, value}] checked as the table keeps values (`clean_values`), every field by its id."""
    if not isinstance(raw, list):
        raise BoardError("bad_arg", name=name, what=_tool_said("table_rows_update"))
    out = []
    for p in raw:
        p = _keys(p, ("field", "value"), ("field", "value"), piece)
        fid = _field_id(t, _need(p, "field", piece), "field", piece)
        value = p.get("value")
        if isinstance(value, bool) or not isinstance(value, (str, int, float, type(None))):
            raise BoardError("bad_arg", name=name, what=_tool_said("table_rows_update"))
        try:
            tables.clean_values(t, [{"field": fid, "value": value}], partial=True)
        except TableError as exc:
            raise BoardError("bad_binding", piece=piece, why=exc.message()) from None
        out.append({"field": fid, "value": value})
    return out


def _tool_said(tool: str) -> str:
    from app.brain.tools_skills import tool_said
    return tool_said(tool)


def _button(raw: Any, piece: str, table: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    """A button: its label, a tool of `BUTTON_TOOLS` and that tool's own arguments, checked
    against its schema, a table's values and conditions by the table's own checks. ``table``: the
    table piece it stands by, the only place ``{row}`` may name a row."""
    b = _keys(raw, _BUTTON_KEYS, _BUTTON_KEYS, piece)
    label = _text(_need(b, "label", piece), "label", piece, config.BOARD_LABEL_CHARS)
    if not label:
        raise BoardError("missing_key", part="label", piece=piece)
    tool = _need(b, "tool", piece)
    if not isinstance(tool, str) or tool not in BUTTON_TOOLS:
        raise BoardError("bad_tool", what=_tool_said(str(tool)) if isinstance(tool, str) else str(tool))
    props, required = _tool_schema(tool)
    what = _tool_said(tool)
    raw_args = b.get("args") or []
    if not isinstance(raw_args, list):
        raise BoardError("bad_value", part="args", piece=piece)
    args: Dict[str, Any] = {}
    for a in raw_args:
        a = _keys(a, ("name", "value"), ("name", "value"), piece)
        name = _need(a, "name", piece)
        if not isinstance(name, str) or name not in props or name in args:
            raise BoardError("bad_arg", name=str(name)[:40], what=what)
        value = _need(a, "value", piece)
        if value == ROW:
            if name != "id" or table is None:
                raise BoardError("row_outside")
            args[name] = ROW
            continue
        if ROW in json.dumps(value, ensure_ascii=False):
            raise BoardError("row_outside")
        try:
            args[name] = _typed(props[name], value)
        except (ValueError, TypeError):
            raise BoardError("bad_arg", name=name, what=what) from None
    if tool.startswith("table_"):
        ref = args.get("table") or (table or {}).get("id")
        if not ref:
            raise BoardError("arg_missing", name="table", what=what)
        t = _find_table(ref, piece)
        if table is not None and t["id"] != table["id"]:
            raise BoardError("bad_arg", name="table", what=what)
        args["table"] = t["id"]
        for k in ("set", "add"):
            if k in args:
                args[k] = _pairs(t, args[k], piece, k)
        if "rows" in args:
            args["rows"] = [_pairs(t, r, piece, "rows") for r in args["rows"]]
        if "where" in args:
            args["where"] = _where(t, args["where"], piece)
            _bound(t, {"where": args["where"]}, piece)
    for name in required:
        if name not in args:
            raise BoardError("arg_missing", name=name, what=what)
    out = {"label": label, "tool": tool, "args": [{"name": k, "value": v} for k, v in args.items()]}
    if "style" in b:
        out["style"] = _one_of(b["style"], ("normal", "prominent"), "style", piece)
    return out


def _piece(raw: Any, pid: str) -> Dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise BoardError("bad_value", part=pid, piece=pid)
    kind = raw.get("type")
    if kind not in PIECES:
        raise BoardError("bad_piece", got=str(kind)[:40])
    piece = f"{piece_said(kind)} ({pid})"
    p = _keys(raw, (*_COMMON, *_PIECE_KEYS[kind]), _ALL_PIECE_KEYS | _ALL_SOURCE_KEYS, piece)
    out: Dict[str, Any] = {"id": pid, "type": kind}
    if "title" in p:
        out["title"] = _text(p["title"], "title", piece, config.BOARD_TITLE_CHARS)
    if kind == "heading":
        out["text"] = _text(_need(p, "text", piece), "text", piece, config.BOARD_TITLE_CHARS)
        out["level"] = _int(p.get("level", 1), "level", piece, 1, 2)
    elif kind == "text":
        if ("text" in p) == ("source" in p):
            raise BoardError("missing_key", part="text", piece=piece)
        if "text" in p:
            out["text"] = _text(p["text"], "text", piece, config.BOARD_TEXT_CHARS)
        else:
            out["source"] = _source(p["source"], kind, piece)
    elif kind == "button":
        out.update(_button({k: p[k] for k in _BUTTON_KEYS if k in p}, piece))
    else:
        out["source"] = _source(_need(p, "source", piece), kind, piece)
        if kind == "stat":
            if "unit" in p:
                out["unit"] = _text(p["unit"], "unit", piece, 20)
            if "alert" in p:
                a = _keys(p["alert"], ("op", "value"), ("op", "value"), piece)
                out["alert"] = {"op": _one_of(_need(a, "op", piece), _ALERT_OPS, "op", piece),
                                "value": _number(_need(a, "value", piece), "value", piece)}
        elif kind == "table" and "row_button" in p:
            out["row_button"] = _button(p["row_button"], piece, tables.get(out["source"]["table"]))
        elif kind == "list":
            if "detail" in p:
                if "table" not in out["source"]:
                    raise BoardError("bad_key", part="detail", piece=piece)
                t = tables.get(out["source"]["table"]) or {}
                out["detail"] = _field_id(t, p["detail"], "detail", piece)
            if "tone" in p:
                out["tone"] = _one_of(p["tone"], ("normal", "warning"), "tone", piece)
            if "empty" in p:
                out["empty"] = _text(p["empty"], "empty", piece, config.BOARD_TITLE_CHARS)
        elif kind == "chart":
            out["style"] = _one_of(_need(p, "style", piece), ("line", "bar"), "style", piece)
    return out


def _source_keys(spec: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """The tables, tasks and spending a page reads, each once: what its stamp is made of."""
    seen: List[Dict[str, Any]] = []
    for p in spec.get("pieces") or []:
        src = p.get("source") or {}
        key = ({"table": src["table"]} if src.get("table") else {"task": src["task"]} if src.get("task")
               else {"spending": True} if src.get("spending") else None)
        for b in (p if p.get("type") == "button" else None, p.get("row_button")):
            table = next((a["value"] for a in (b or {}).get("args") or [] if a["name"] == "table"), None)
            if table and {"table": table} not in seen:
                seen.append({"table": table})
        if key and key not in seen:
            seen.append(key)
    return seen


def buttons(spec: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Every button of a page with the piece it is on: {piece, button}."""
    out = []
    for p in spec.get("pieces") or []:
        if p.get("type") == "button":
            out.append({"piece": p["id"], "button": {k: p[k] for k in _BUTTON_KEYS if k in p}})
        elif p.get("row_button"):
            out.append({"piece": p["id"], "button": p["row_button"]})
    return out


def clean_spec(raw: Any, *, next_piece: int = 1, keep: Iterable[str] = (),
               keep_broken: bool = False) -> Tuple[Dict[str, Any], int, List[Dict[str, str]]]:
    """The one check every description goes through: (the page by ids, the next piece number,
    the pieces kept broken). A piece keeps its id when it is one of ``keep``; any other is given
    the next (never one given before). ``keep_broken`` (a step back to an old version): a piece
    whose table, field or task is gone stays as it was, and is drawn as gone, instead of refusing
    the page. BoardError otherwise, and nothing is written."""
    page = _say("board_piece_page")
    found = _keys(raw, _PAGE_KEYS, _PAGE_KEYS, page)
    schema = found.get("schema", SCHEMA)
    if schema != SCHEMA or isinstance(schema, bool):
        raise BoardError("schema", got=str(schema)[:12])
    title = _text(_need(found, "title", page), "title", page, config.BOARD_TITLE_CHARS)
    if not title or not match_key(title):
        raise BoardError("missing_key", part="title", piece=page)
    icon = found.get("icon")
    if icon is not None and icon not in BOARD_ICONS:
        raise BoardError("bad_icon", got=str(icon)[:40])
    pieces_in = found.get("pieces", [])
    if not isinstance(pieces_in, list):
        raise BoardError("bad_value", part="pieces", piece=page)
    if len(pieces_in) > config.BOARD_PIECES_MAX:
        raise BoardError("limit_pieces", n=config.BOARD_PIECES_MAX)
    keep = set(keep)
    used: set = set()
    pieces: List[Dict[str, Any]] = []
    broken: List[Dict[str, str]] = []
    n = max(1, int(next_piece))
    for raw_piece in pieces_in:
        given = raw_piece.get("id") if isinstance(raw_piece, Mapping) else None
        if isinstance(given, str) and given in keep and given not in used:
            pid = given
        else:
            pid, n = f"p{n}", n + 1
        used.add(pid)
        try:
            pieces.append(_piece(raw_piece, pid))
        except BoardError as exc:
            if not keep_broken or exc.kind != "bad_binding" or not isinstance(raw_piece, Mapping):
                raise
            pieces.append({**raw_piece, "id": pid})
            broken.append({"id": pid, "message": exc.message()})
        except TableError as exc:   # a table read that failed (busy)
            raise BoardError("busy") from exc
    spec = {"schema": SCHEMA, "title": title, "icon": icon, "pieces": pieces}
    if len(buttons(spec)) > config.BOARD_BUTTONS_MAX:
        raise BoardError("limit_buttons", n=config.BOARD_BUTTONS_MAX)
    if len(_source_keys(spec)) > config.BOARD_SOURCES_MAX:
        raise BoardError("limit_sources", n=config.BOARD_SOURCES_MAX)
    if len(json.dumps(spec, ensure_ascii=False, default=str).encode("utf-8")) > config.BOARD_SPEC_BYTES:
        raise BoardError("limit_size")
    return spec, n, broken


# ── shown by names ───────────────────────────────────────────────────────────

def _field_name(t: Optional[Mapping[str, Any]], fid: Any) -> Any:
    if not t or not isinstance(fid, str):
        return fid
    try:
        return tables.field_of(t, fid, every=True)["name"]
    except TableError:
        return fid


def named(spec: Mapping[str, Any]) -> Dict[str, Any]:
    """The description as he names things: his tables' and fields' names now, a task by its title."""
    from app.blocks import tasks
    cache: Dict[str, Optional[Dict[str, Any]]] = {}

    def table(tid: str) -> Optional[Dict[str, Any]]:
        if tid not in cache:
            cache[tid] = tables.get(tid)
        return cache[tid]

    def by_names(src: Mapping[str, Any]) -> Dict[str, Any]:
        out = dict(src)
        t = table(src["table"]) if src.get("table") else None
        if t is not None:
            out["table"] = t["name"]
        for k in ("x", "y", "field", "detail"):
            if k in out:
                out[k] = _field_name(t, out[k])
        if "columns" in out:
            out["columns"] = [_field_name(t, c) for c in out["columns"]]
        for k in ("where", "sort"):
            if k in out:
                out[k] = [{**c, "field": _field_name(t, c.get("field")),
                           **({"than_field": _field_name(t, c["than_field"])} if c.get("than_field") else {})}
                          for c in out[k]]
        if isinstance(out.get("aggregate"), Mapping):
            out["aggregate"] = {**out["aggregate"], **{k: _field_name(t, out["aggregate"][k])
                                                       for k in ("field", "times") if out["aggregate"].get(k)}}
        if src.get("task"):
            out["task"] = (tasks.get(src["task"]) or {}).get("text") or src["task"]
        return out

    def button(b: Mapping[str, Any], t_id: Optional[str]) -> Dict[str, Any]:
        args = {a["name"]: a["value"] for a in b.get("args") or []}
        t = table(args.get("table") or t_id) if (args.get("table") or t_id) else None
        shown = []
        for k, v in args.items():
            if k == "table" and t is not None:
                v = t["name"]
            elif k in ("set", "add") and isinstance(v, list):
                v = [{**p, "field": _field_name(t, p.get("field"))} for p in v]
            elif k == "rows" and isinstance(v, list):
                v = [[{**p, "field": _field_name(t, p.get("field"))} for p in r] for r in v]
            elif k == "where" and isinstance(v, list):
                v = by_names({"where": v, "table": (t or {}).get("id")})["where"]
            shown.append({"name": k, "value": v})
        return {**b, "args": shown}

    pieces = []
    for p in spec.get("pieces") or []:
        out = dict(p)
        src = p.get("source") or {}
        if src:
            out["source"] = by_names(src)
        if "detail" in p:
            out["detail"] = _field_name(table(src.get("table", "")), p["detail"])
        if p.get("type") == "button":
            out.update(button(p, None))
        if p.get("row_button"):
            out["row_button"] = button(p["row_button"], src.get("table"))
        pieces.append(out)
    return {**spec, "pieces": pieces}


# ── the board's own row ──────────────────────────────────────────────────────

def _public(doc: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    if doc is None:
        return None
    keep = ("title", "icon", "spec", "current", "rev", "lang", "sources", "created_at", "updated_at",
            "deleted_at", "next_piece")
    return {"id": doc["_id"], **{k: doc.get(k) for k in keep}}


def all_boards() -> List[Dict[str, Any]]:
    """His live pages, oldest first."""
    coll = _coll(BOARDS)
    if coll is None:
        return []
    try:
        return [_public(d) for d in coll.find({"deleted_at": None}).sort("created_at", 1).max_time_ms(READ_MS)]
    except PyMongoError as exc:
        raise BoardError("busy") from exc


def get(board_id: str) -> Optional[Dict[str, Any]]:
    """His live page by its id, or None (another user's is never found)."""
    coll = _coll(BOARDS)
    if coll is None or not board_id:
        return None
    return _public(coll.find_one({"_id": str(board_id), "deleted_at": None}))


def _deleted() -> List[Dict[str, Any]]:
    """His deleted pages still waiting their seven days, newest deleted first, one per title."""
    coll = _coll(BOARDS)
    if coll is None:
        return []
    seen: Dict[str, Dict[str, Any]] = {}
    for d in coll.find({"deleted_at": {"$ne": None}}).sort("deleted_at", -1):
        seen.setdefault(match_key(d.get("title") or ""), _public(d))
    return list(seen.values())


def _named(said: str, boards: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    found = match_rows(said, [{**b, "text": b["title"]} for b in boards])
    if found["status"] == "matched" and found.get("tier") != "fuzzy":
        return {k: v for k, v in found["row"].items() if k != "text"}
    return None


def find(ref: Any, *, deleted: bool = False) -> Dict[str, Any]:
    """A page by its id or his name for it (exact, then contained). With ``deleted`` his deleted
    pages are found too, after the live ones, newest deleted first: how one comes back."""
    said = str(ref or "").strip()
    by_id = get(said) if re.fullmatch(r"[0-9a-f]{32}", said) else None
    if by_id is not None:
        return by_id
    live = all_boards()
    found = _named(said, live)
    if found is None and deleted:
        gone = _deleted()
        found = next((b for b in gone if b["id"] == said), None) or _named(said, gone)
    if found is not None:
        return found
    raise BoardError("missing", said=said[:60], boards=_say("sep").join(
        f"«{b['title']}»" for b in live) or _say("board_none_yet"))


def _title_taken(title: str, but: str = "") -> bool:
    coll = _coll(BOARDS)
    return coll is not None and coll.find_one(
        {"name_key": match_key(title), "deleted_at": None, **({"_id": {"$ne": but}} if but else {})},
        {"_id": 1}) is not None


def _version_row(board_id: str, n: int, spec: Mapping[str, Any], reason: str,
                 restored_from: Optional[int]) -> Dict[str, Any]:
    return {"_id": f"{board_id}:{n}", "board": board_id, "version": n, "title": spec["title"],
            "icon": spec.get("icon"), "spec": dict(spec), "reason": reason,
            **({"restored_from": restored_from} if restored_from else {}), "at": _base.now()}


def _guarded(fn):
    try:
        return fn()
    except DuplicateKeyError as exc:
        raise BoardError("exists", title="") from exc
    except PyMongoError as exc:
        raise BoardError("busy") from exc


def create(raw: Any, *, doc_id: Optional[str] = None, language: str = "ar") -> Dict[str, Any]:
    """Make his page, version 1, or BoardError. The same id again gives back the page it made."""
    coll, vers = _coll(BOARDS), _coll(VERSIONS)
    if coll is None or vers is None:
        raise BoardError("busy")
    if doc_id and get(doc_id) is not None:
        return get(doc_id) or {}
    spec, next_piece, _ = clean_spec(raw)
    if _title_taken(spec["title"]):
        raise BoardError("exists", title=spec["title"])
    if coll.count_documents({"deleted_at": None}) >= config.BOARDS_MAX:
        raise BoardError("limit_boards", n=config.BOARDS_MAX)
    now = _base.now()
    doc = {"_id": doc_id or _base.new_id(), "title": spec["title"], "name_key": match_key(spec["title"]),
           "icon": spec.get("icon"), "spec": spec, "current": 1, "next_version": 2,
           "next_piece": next_piece, "sources": _source_keys(spec), "rev": 1, "lang": language,
           "created_at": now, "updated_at": now, "deleted_at": None}

    def apply(session):
        coll.insert_one(doc, session=session)
        vers.insert_one(_version_row(doc["_id"], 1, spec, "new", None), session=session)

    try:
        _guarded(lambda: _base.write("created", BOARDS, doc["_id"], coll, created=doc,
                                     text=doc["title"], apply=apply))
    except BoardError as exc:
        if exc.code == "exists":
            raise BoardError("exists", title=spec["title"]) from exc
        raise
    return get(doc["_id"]) or _public(doc) or {}


def save(board_id: str, raw: Any, *, reason: str = "edit", restored_from: Optional[int] = None,
         keep_broken: bool = False) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    """A new version of his page from ``raw`` (checked whole by `clean_spec`, its pieces keeping
    their ids): (the page after, the pieces kept broken). The version number is taken with `$inc`
    in the write's own transaction, so two writers never share one and none is given twice."""
    coll, vers = _coll(BOARDS), _coll(VERSIONS)
    doc = coll.find_one({"_id": str(board_id), "deleted_at": None}) if coll is not None else None
    if doc is None:
        raise BoardError("missing", said=str(board_id)[:60], boards="")
    keep = {p["id"] for p in (doc.get("spec") or {}).get("pieces") or []}
    if isinstance(raw, Mapping):
        keep |= {p.get("id") for p in raw.get("pieces") or [] if isinstance(p, Mapping)
                 and isinstance(p.get("id"), str) and _PIECE_ID.match(p["id"])
                 and int(p["id"][1:]) < int(doc.get("next_piece") or 1)}
    spec, next_piece, broken = clean_spec(raw, next_piece=int(doc.get("next_piece") or 1), keep=keep,
                                          keep_broken=keep_broken)
    if match_key(spec["title"]) != doc.get("name_key") and _title_taken(spec["title"], doc["_id"]):
        raise BoardError("exists", title=spec["title"])

    def apply(session):
        before = coll.find_one_and_update(
            {"_id": doc["_id"], "deleted_at": None},
            {"$inc": {"next_version": 1, "rev": 1},
             "$set": {"title": spec["title"], "name_key": match_key(spec["title"]), "icon": spec.get("icon"),
                      "spec": spec, "next_piece": next_piece, "sources": _source_keys(spec),
                      "updated_at": _base.now()}},
            return_document=ReturnDocument.BEFORE, session=session)
        if before is None:
            raise BoardError("busy")
        n = int(before.get("next_version") or 2)
        coll.update_one({"_id": doc["_id"]}, {"$set": {"current": n}}, session=session)
        vers.insert_one(_version_row(doc["_id"], n, spec, reason, restored_from), session=session)
        kept = list(vers.find({"board": doc["_id"]}, {"version": 1}, session=session).sort("version", 1))
        extra = [v["_id"] for v in kept if v["version"] != n][:max(0, len(kept) - config.BOARD_VERSIONS_MAX)]
        if extra:
            vers.delete_many({"_id": {"$in": extra}}, session=session)

    _guarded(lambda: _base.write("updated", BOARDS, doc["_id"], coll, text=spec["title"], apply=apply))
    return get(doc["_id"]) or {}, broken


def remove(board_id: str) -> Dict[str, Any]:
    """The page goes, softly: back by an undo or `undelete` within `KEEP_DAYS`, its versions with it."""
    coll = _coll(BOARDS)
    doc = coll.find_one({"_id": str(board_id), "deleted_at": None}) if coll is not None else None
    if doc is None:
        raise BoardError("missing", said=str(board_id)[:60], boards="")
    now = _base.now()
    _guarded(lambda: _base.write("updated", BOARDS, doc["_id"], coll, text=doc["title"], apply=lambda s: coll.update_one(
        {"_id": doc["_id"]}, {"$set": {"deleted_at": now, "expire_at": now + timedelta(days=KEEP_DAYS),
                                       "name_key": None, "updated_at": now}, "$inc": {"rev": 1}}, session=s)))
    return _public(doc) or {}


def undelete(board_id: str) -> Dict[str, Any]:
    """A deleted page back as it was, while it waits its seven days."""
    coll = _coll(BOARDS)
    doc = coll.find_one({"_id": str(board_id), "deleted_at": {"$ne": None}}) if coll is not None else None
    if doc is None:
        raise BoardError("missing", said=str(board_id)[:60], boards="")
    if _title_taken(doc["title"]):
        raise BoardError("exists", title=doc["title"])
    if coll.count_documents({"deleted_at": None}) >= config.BOARDS_MAX:
        raise BoardError("limit_boards", n=config.BOARDS_MAX)
    _guarded(lambda: _base.write("updated", BOARDS, doc["_id"], coll, text=doc["title"], apply=lambda s: coll.update_one(
        {"_id": doc["_id"]}, {"$set": {"deleted_at": None, "expire_at": None, "name_key": match_key(doc["title"]),
                                       "updated_at": _base.now()}, "$inc": {"rev": 1}}, session=s)))
    return get(doc["_id"]) or {}


def versions(board_id: str) -> List[Dict[str, Any]]:
    """His page's versions kept, newest first: {version, at, reason, restored_from, pieces, title}."""
    vers = _coll(VERSIONS)
    if vers is None:
        return []
    return [{"version": v["version"], "at": v.get("at"), "reason": v.get("reason"),
             "restored_from": v.get("restored_from"), "title": v.get("title"),
             "pieces": len((v.get("spec") or {}).get("pieces") or [])}
            for v in vers.find({"board": str(board_id)}).sort("version", -1)]


def version(board_id: str, n: int) -> Optional[Dict[str, Any]]:
    vers = _coll(VERSIONS)
    row = vers.find_one({"board": str(board_id), "version": int(n)}) if vers is not None else None
    return {k: row.get(k) for k in ("version", "title", "icon", "spec", "reason", "restored_from", "at")} if row else None


def restore(board_id: str, steps: int = 1, to_version: Optional[int] = None
            ) -> Tuple[Dict[str, Any], int, List[Dict[str, str]]]:
    """A new version copied from an older one (``to_version``, else ``steps`` back): «again» goes on
    back from the version the last step back came from. Checked again: a piece whose binding is
    gone stays, drawn as gone. (the page after, the version it came from, the pieces broken)."""
    board = get(board_id)
    if board is None:
        raise BoardError("missing", said=str(board_id)[:60], boards="")
    kept = versions(board_id)
    oldest = min((v["version"] for v in kept), default=1)
    if to_version is not None:
        target = int(to_version)
        if target == board["current"]:
            raise BoardError("no_old_version", n=oldest)
    else:
        now = next((v for v in kept if v["version"] == board["current"]), {})
        base = now.get("restored_from") if now.get("reason") == "restore" else board["current"]
        target = int(base or board["current"]) - max(1, int(steps or 1))
    old = version(board_id, target)
    if old is None:
        raise BoardError("no_old_version", n=oldest)
    after, broken = save(board_id, old["spec"], reason="restore", restored_from=target, keep_broken=True)
    return after, target, broken


def written(op: str, doc_id: str, before: Optional[Mapping[str, Any]], session) -> None:
    """Inside the write's own transaction (`_base.write`): a page's versions wait with it while it
    is deleted (and come back with it), go with it when an undo takes back its making, and his
    phones are told."""
    vers = _base.coll(VERSIONS)
    if op == "deleted":
        vers.delete_many({"board": doc_id}, session=session)
    elif op == "updated":
        doc = _base.coll(BOARDS).find_one({"_id": doc_id}, {"deleted_at": 1, "expire_at": 1}, session=session) or {}
        if bool(doc.get("deleted_at")) != bool((before or {}).get("deleted_at")):
            vers.update_many({"board": doc_id}, {"$set": {"expire_at": doc.get("expire_at")}}
                             if doc.get("deleted_at") else {"$unset": {"expire_at": ""}}, session=session)
    from app.services import schedule_sync
    schedule_sync.changed("board")


def undo_before(handle, doc_id: str, before: Dict[str, Any]) -> Dict[str, Any]:
    """What an undo puts back on a page's row: the page as it was, but its counters as they are,
    so a version number or a piece id is never given again and the app sees the change."""
    now = handle.find_one({"_id": doc_id}, {"next_version": 1, "next_piece": 1, "rev": 1}) or {}
    return {**before, "next_version": max(int(now.get("next_version") or 0), int(before.get("next_version") or 0)),
            "next_piece": max(int(now.get("next_piece") or 0), int(before.get("next_piece") or 0)),
            "rev": int(now.get("rev") or before.get("rev") or 0) + 1}


def undo_room(effects: List[Dict[str, Any]]) -> None:
    """`_base.undo`'s check before it writes: a page brought back under a title a newer live page
    took, or past `BOARDS_MAX`, is refused, nothing written."""
    coll = _coll(BOARDS)
    if coll is None:
        return
    gained = 0
    for e in effects:
        before = e.get("before") or {}
        if e.get("op") == "updated" and before and not before.get("deleted_at"):
            doc = coll.find_one({"_id": e["id"]}, {"deleted_at": 1}) or {}
            if doc.get("deleted_at"):
                if _title_taken(before.get("title") or "", e["id"]):
                    raise BoardError("exists", title=before.get("title") or "")
                gained += 1
    if gained and coll.count_documents({"deleted_at": None}) + gained > config.BOARDS_MAX:
        raise BoardError("limit_boards", n=config.BOARDS_MAX)


def using(table_id: str, field_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """His live pages that read this table (and name this field): [{id, title}]."""
    out = []
    for b in all_boards():
        for p in (b.get("spec") or {}).get("pieces") or []:
            src = p.get("source") or {}
            parts = [src] if src.get("table") == table_id else []
            for btn in (p if p.get("type") == "button" else None, p.get("row_button")):
                args = {a["name"]: a["value"] for a in (btn or {}).get("args") or []}
                if args.get("table") == table_id or (btn is p.get("row_button") and src.get("table") == table_id):
                    parts.append(args)
            if "detail" in p and src.get("table") == table_id:
                parts.append({"detail": p["detail"]})
            if parts and (field_id is None or tables._names_field(
                    [{k: v for k, v in x.items() if k != "table"} for x in parts], field_id)):
                out.append({"id": b["id"], "title": b["title"]})
                break
    return out


# ── working a page out ───────────────────────────────────────────────────────

def _gone(code: str, **slots: Any) -> Dict[str, Any]:
    return {"code": code, "message": _say(f"board_{code}", **slots)}


def _shown_value(f: Optional[Mapping[str, Any]], value: Any) -> str:
    from app.brain import lang
    if value in (None, ""):
        return ""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        text = lang.number(value)
        return f"{text} {f['unit']}" if f and f.get("unit") else text
    return str(value)


class _Reads:
    """One request's reads: every table read once, however many pieces stand on it."""

    def __init__(self) -> None:
        self.tables: Dict[str, Optional[Dict[str, Any]]] = {}
        self.rows: Dict[str, List[Dict[str, Any]]] = {}

    def table(self, tid: str) -> Optional[Dict[str, Any]]:
        if tid not in self.tables:
            self.tables[tid] = tables.get(tid)
        return self.tables[tid]

    def rows_of(self, t: Mapping[str, Any]) -> List[Dict[str, Any]]:
        if t["id"] not in self.rows:
            self.rows[t["id"]] = tables._read_all(t)
        return self.rows[t["id"]]


def _broken_field(t: Mapping[str, Any], src: Mapping[str, Any]) -> Optional[str]:
    """The name of a field the source names that is no longer in the table, else None."""
    live = {f["id"] for f in t.get("fields") or []}
    named_ids = [src.get(k) for k in ("x", "y", "field")] + list(src.get("columns") or []) + [
        c.get(k) for c in [*(src.get("where") or []), *(src.get("sort") or [])] for k in ("field", "than_field")]
    named_ids += [(src.get("aggregate") or {}).get(k) for k in ("field", "times")]
    for fid in named_ids:
        if isinstance(fid, str) and fid and fid not in live:
            return str(_field_name(t, fid))
    return None


def _table_data(p: Mapping[str, Any], reads: _Reads) -> Dict[str, Any]:
    src = p["source"]
    t = reads.table(src["table"])
    if t is None:
        return {"error": _gone("table_gone")}
    gone = _broken_field(t, src) or (_field_name(t, p["detail"]) if p.get("detail") and p["detail"] not in {
        f["id"] for f in t["fields"]} else None)
    if gone:
        return {"error": _gone("piece_gone", field=gone, table=t["name"])}
    try:
        # Its columns are what it shows, not what it reads: the naming field always comes.
        q = tables.clean_query(t, {k: v for k, v in _query_of(src).items() if k != "columns"})
        found = tables.select(t, q, clean=True, rows=reads.rows_of(t))
    except TableError as exc:
        return {"error": {"code": exc.code, "message": exc.message()}}
    fields = {f["id"]: f for f in t["fields"]}
    kind = p["type"]
    if kind == "stat":
        value = found.get("value")
        unit = p.get("unit") or (fields.get((src.get("aggregate") or {}).get("field") or "") or {}).get("unit")
        return {"data": {"value": value, "unit": unit, "alert": _alert(p.get("alert"), value)}}
    if kind == "rating":
        values = [r["values"].get(src["field"]) for r in found["rows"]]
        nums = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
        avg = round(sum(nums) / len(nums), 2) if nums else None
        return {"data": {"value": avg, "max": fields[src["field"]].get("max") or tables.RATING_MAX,
                         "count": len(nums)}}
    if kind == "chart":
        x, y = fields[src["x"]], fields.get(src.get("y") or "")
        if src["op"] == "none":
            points = [{"x": r["values"].get(src["x"]), "y": r["values"].get(src["y"])} for r in found["rows"]
                      if r["values"].get(src["x"]) not in (None, "")]
        else:
            points = [{"x": g["key"], "y": g["value"]} for g in found["groups"] if g["key"] not in (None, "")]
        return {"data": {"style": p["style"], "x": {"name": x["name"], "type": x["type"]},
                         "y": {"name": y["name"] if y else _say("board_count"),
                               **({"unit": y["unit"]} if y and y.get("unit") else {})},
                         "points": points[:config.BOARD_CHART_POINTS]}}
    rows = found["rows"]
    if kind == "list":
        cut = rows[:min(src.get("limit") or config.BOARD_LIST_ITEMS, config.BOARD_LIST_ITEMS)]
        items = [{"id": r["id"], "title": r["text"] or "—",
                  **({"detail": _shown_value(fields.get(p["detail"]), r["values"].get(p["detail"]))}
                     if p.get("detail") else {})} for r in cut]
        return {"data": {"items": items, "count": found["count"], "more": max(0, found["count"] - len(cut))}}
    order = [t["key_field"], *[c for c in (src.get("columns") or [f["id"] for f in t["fields"]])
                              if c != t["key_field"]]]
    columns = [{"id": fid, "name": fields[fid]["name"], "type": fields[fid]["type"],
                **{k: fields[fid][k] for k in ("unit", "options", "max") if k in fields[fid]}}
               for fid in order if fid in fields]
    cut = rows[:config.BOARD_TABLE_ROWS]
    # The table's pinned column, when the piece shows it; else the row's number is.
    pinned = t.get("pinned") if any(c["id"] == t.get("pinned") for c in columns) else ""
    return {"data": {"columns": columns, "pinned": pinned, "rows": [
        {"id": r["id"], "text": r["text"], "values": {c["id"]: r["values"].get(c["id"]) for c in columns}}
        for r in cut], "count": found["count"], "more": max(0, found["count"] - len(cut))}}


def _alert(alert: Optional[Mapping[str, Any]], value: Any) -> bool:
    if not alert or not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    limit = alert["value"]
    return {"lt": value < limit, "lte": value <= limit, "gt": value > limit, "gte": value >= limit,
            "eq": value == limit, "ne": value != limit}[alert["op"]]


def _http(url: Any) -> Optional[str]:
    return url if isinstance(url, str) and re.match(r"^https?://", url, re.IGNORECASE) else None


def _task_data(p: Mapping[str, Any]) -> Dict[str, Any]:
    from app import notify
    from app.blocks import tasks
    src = p["source"]
    if tasks.get(src["task"]) is None:
        return {"error": _gone("task_gone")}
    results = notify.of_task(src["task"], limit=config.BOARD_LIST_ITEMS)
    if p["type"] == "text":
        last = results[0] if results else None
        return {"data": {"text": str((last or {}).get("body") or ""), "at": (last or {}).get("at")}}
    items: List[Dict[str, Any]] = []
    for r in results:
        found = [i for i in r.get("items") or [] if isinstance(i, Mapping)]
        if found:
            items += [{"title": str(i.get("title") or "")[:200], "at": r.get("at"),
                       **({"url": _http(i.get("url"))} if _http(i.get("url")) else {})} for i in found]
        else:
            body = str(r.get("body") or "").strip()
            items.append({"title": str(r.get("title") or body.split("\n")[0])[:200],
                          "detail": body[:300], "at": r.get("at")})
    most = min(src.get("limit") or config.BOARD_LIST_ITEMS, config.BOARD_LIST_ITEMS)
    return {"data": {"items": items[:most], "count": len(items), "more": max(0, len(items) - most)}}


def _spending_data(p: Mapping[str, Any]) -> Dict[str, Any]:
    from app.blocks import entries
    from app.brain import when as W
    from app.utils.time import USER_TZ
    src = p["source"]
    since, until = W.period_range(src.get("period") or "month")
    total, by = 0.0, {}
    for e in entries.each_in_range("expense", since=since, until=until):
        amount = (e.get("data") or {}).get("amount")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            continue
        total += amount
        if src.get("by") == "day":
            at = e.get("at")
            key = (at.replace(tzinfo=at.tzinfo or timezone.utc).astimezone(USER_TZ).date().isoformat()
                   if isinstance(at, datetime) else "")
        else:
            key = str((e.get("data") or {}).get("category") or "other")
        by[key] = by.get(key, 0) + amount
    if p["type"] == "stat":
        value = tables._whole(round(total, 2))
        return {"data": {"value": value, "unit": p.get("unit"), "alert": _alert(p.get("alert"), value)}}
    points = [{"x": k if src["by"] == "day" else _say(f"board_category_{k}") if f"board_category_{k}" in _phrases()
               else k, "y": tables._whole(round(v, 2))} for k, v in sorted(by.items())]
    return {"data": {"style": p["style"], "x": {"name": _say(f"board_by_{src['by']}"),
                                                "type": "date" if src["by"] == "day" else "choice"},
                     "y": {"name": _say("board_spent")}, "points": points[:config.BOARD_CHART_POINTS]}}


def _phrases() -> Dict[str, Any]:
    from app.brain import lang
    return lang.PHRASES


def _button_state(b: Mapping[str, Any], reads: _Reads, tables_on: bool) -> Dict[str, Any]:
    """Whether a button can be pressed here and now, and why not, in his words."""
    tool = b.get("tool")
    if tool not in BUTTON_TOOLS:
        return {"enabled": False, "why": _say("board_button_tool_gone")}
    if str(tool).startswith("table_"):
        if not tables_on:
            return {"enabled": False, "why": _say("board_tables_off")}
        table = next((a["value"] for a in b.get("args") or [] if a["name"] == "table"), None)
        if not table or reads.table(table) is None:
            return {"enabled": False, "why": _say("board_table_gone")}
    return {"enabled": True}


def resolve(board: Mapping[str, Any], user_id: str, spec: Optional[Mapping[str, Any]] = None
            ) -> List[Dict[str, Any]]:
    """Every piece worked out: [{id, data} | {id, error: {code, message}}]. A piece that cannot be
    (its table, field or task gone, the tables' switch off) never stops the rest."""
    from app.utils import flags
    t0 = time.perf_counter()
    spec = spec or board.get("spec") or {}
    reads = _Reads()
    tables_on = flags.on(tables.SWITCH, user_id)
    out: List[Dict[str, Any]] = []
    for p in spec.get("pieces") or []:
        kind, src = p.get("type"), p.get("source") or {}
        try:
            if kind == "button":
                got = {"data": _button_state(p, reads, tables_on)}
            elif src.get("table"):
                got = _table_data(p, reads) if tables_on else {"error": _gone("tables_off")}
                if p.get("row_button") and "data" in got:
                    got["data"]["button"] = _button_state(p["row_button"], reads, tables_on)
            elif src.get("task"):
                got = _task_data(p)
            elif src.get("spending"):
                got = _spending_data(p)
            elif kind in ("heading", "text"):
                got = {"data": {}}
            else:
                got = {"error": _gone("piece_unreadable")}
        except (KeyError, TypeError, ValueError):   # a piece kept broken by a step back
            got = {"error": _gone("piece_unreadable")}
        except PyMongoError:
            got = {"error": _gone("busy")}
        out.append({"id": p.get("id"), **got})
    logger.info("[boards] resolve %s %.0fms pieces=%d tables=%d", board.get("id"),
                (time.perf_counter() - t0) * 1000, len(out), len(reads.tables))
    return out


def stamp(board: Mapping[str, Any], user_id: str, language: str) -> str:
    """The page's short mark: its `rev`, each table's `rev` it reads, each task's newest result,
    his log's place when it reads his spending, the language and the tables' switch. Read from
    two fields a table and one result row, never a row of data: the page's ETag."""
    from app import notify
    from app.blocks import events
    from app.utils import flags
    parts: List[Any] = [board.get("id"), board.get("rev"), language, flags.on(tables.SWITCH, user_id)]
    srcs = board.get("sources") or []
    table_ids = [s["table"] for s in srcs if s.get("table")]
    if table_ids:
        coll = _coll(tables.TABLES)
        found = {d["_id"]: d.get("rev") for d in coll.find({"_id": {"$in": table_ids}, "deleted_at": None},
                                                            {"rev": 1, "fields": 1})} if coll is not None else {}
        parts += [(tid, found.get(tid)) for tid in table_ids]
    results = _coll(notify.RESULTS)
    for s in srcs:
        if s.get("task") and results is not None:
            last = results.find_one({"task_id": s["task"]}, {"_id": 1}, sort=[("at", -1)])
            parts.append((s["task"], (last or {}).get("_id")))
        if s.get("spending"):
            parts.append(("log", events.last_seq(), datetime.now(timezone.utc).date().isoformat()))
    return hashlib.sha256(json.dumps(parts, default=str).encode("utf-8")).hexdigest()[:20]


# ── pressing a button ────────────────────────────────────────────────────────

def _button_of(spec: Mapping[str, Any], piece_id: str) -> Optional[Dict[str, Any]]:
    return next((b["button"] for b in buttons(spec) if b["piece"] == piece_id), None)


def _call(button: Mapping[str, Any], row_id: Optional[str]) -> Tuple[str, Dict[str, Any]]:
    args = {a["name"]: (row_id if a["value"] == ROW else a["value"]) for a in button.get("args") or []}
    return button["tool"], args


def _run(user_id: str, label: str, tool: str, args: Dict[str, Any], *, confirmed: bool = False,
         held_ids: Optional[List[str]] = None) -> Tuple[Dict[str, Any], str]:
    """The button's call through `tools.execute`, the chat's own path, as the app: every guard of
    the tool (its switch, its limits, its question) runs as it does there. One trace row, no model."""
    from app.blocks import changes
    from app.brain import lang, tools
    from app.brain.ctx import TurnCtx
    from app.features import trace_store
    turn = _base.new_id()
    ctx = TurnCtx(user_id=user_id, message=label, turn_id=turn, source="app", confirmed=confirmed,
                  held_ids=held_ids)
    trace = trace_store.Trace(user_id, "board", turn_id=turn)
    with trace_store.using(trace), changes.recording(turn):
        result = tools.execute(tool, dict(args), ctx)
    reply = str(result.get("reply") or result.get("summary") or "")
    if not result.get("ok") and not result.get("needs_confirmation") and not reply:
        reply = lang.say("board_press_failed")
    trace.finish(request=label, reply=reply, routed_by="board",
                 error=None if result.get("ok") or result.get("needs_confirmation") else str(result.get("error") or ""))
    return result, turn


def _offer(turn: str, label: str) -> Optional[Dict[str, Any]]:
    """The «undo» under a done press: what the press wrote, by its turn."""
    from app.blocks import changes
    return {"turn": turn, "label": f"«{label}»"} if changes.of_turn(turn) else None


def _outcome(result: Mapping[str, Any], turn: str, label: str) -> Dict[str, Any]:
    from app.brain import lang
    if result.get("ok"):
        return {"done": True, "reply": str(result.get("reply") or lang.say("board_press_done")),
                **({"undo": _offer(turn, label)} if _offer(turn, label) else {})}
    return {"done": False, "reply": str(result.get("reply") or lang.say("board_press_failed"))}


def press(user_id: str, board_id: str, press_id: str, piece_id: str, row_id: Optional[str],
          seen_version: Optional[int]) -> Dict[str, Any]:
    """A button pressed in the app: once per press id (the same id again answers what the first
    did). A button whose meaning changed since the version he saw is refused with the page. A call
    the tool holds for a yes keeps the press `held`, its question for the app to ask."""
    from app.brain import confirm
    presses = _coll(PRESSES)
    if presses is None:
        raise BoardError("busy")
    again = presses.find_one({"_id": press_id})
    if again is not None:
        return _answered(again)
    board = get(board_id)
    if board is None:
        raise BoardError("missing", said="", boards="")
    button = _button_of(board["spec"], piece_id)
    if seen_version is not None and int(seen_version) != int(board["current"]):
        old = version(board_id, int(seen_version))
        was = _button_of(old["spec"], piece_id) if old else None
        if button is None or was is None or (was.get("tool"), was.get("args")) != (button.get("tool"), button.get("args")):
            raise BoardError("changed")
    if button is None:
        raise BoardError("not_a_button")
    piece = next(p for p in board["spec"]["pieces"] if p["id"] == piece_id)
    reads = _Reads()
    from app.utils import flags
    state = _button_state(button, reads, flags.on(tables.SWITCH, user_id))
    if not state["enabled"]:
        raise BoardError("button_off", why=state["why"])
    if any(a["value"] == ROW for a in button.get("args") or []):
        if not row_id or not _row_on(piece, str(row_id), reads):
            raise BoardError("row_gone")
    tool, args = _call(button, str(row_id) if row_id else None)
    now = _base.now()
    try:
        presses.insert_one({"_id": press_id, "board": board_id, "version": board["current"], "piece": piece_id,
                            "row": row_id, "state": "running", "tool": tool, "args": args, "at": now,
                            "expire_at": now + timedelta(days=PRESS_DAYS)})
    except DuplicateKeyError:
        mine = presses.find_one({"_id": press_id})
        if mine is None:            # another account's id: never his, never run
            raise BoardError("busy") from None
        return _answered(mine)
    result, turn = _run(user_id, button["label"], tool, args)
    if result.get("needs_confirmation"):
        question = confirm.question(str(result.get("summary") or ""))
        presses.update_one({"_id": press_id}, {"$set": {
            "state": "held", "summary": question, "ids": list(result.get("ids") or []), "turn": turn,
            "outcome": {"held": True, "press": press_id, "question": question}}})
        return {"held": True, "press": press_id, "question": question}
    outcome = _outcome(result, turn, button["label"])
    presses.update_one({"_id": press_id}, {"$set": {"state": "done" if result.get("ok") else "refused",
                                                    "turn": turn, "outcome": outcome}})
    return outcome


def _row_on(piece: Mapping[str, Any], row_id: str, reads: _Reads) -> bool:
    """The row is his, of the piece's table, and still inside the piece's conditions."""
    src = piece.get("source") or {}
    t = reads.table(src.get("table") or "")
    if t is None:
        return False
    try:
        found = tables.select(t, tables.clean_query(t, {"where": src.get("where") or []}), clean=True,
                              rows=reads.rows_of(t))
    except TableError:
        return False
    return any(r["id"] == row_id for r in found["rows"])


def _answered(row: Mapping[str, Any]) -> Dict[str, Any]:
    if row.get("state") == "running":
        return {"done": False, "running": True, "reply": _say("board_press_running")}
    return dict(row.get("outcome") or {})


def answer(user_id: str, board_id: str, press_id: str, yes: bool) -> Dict[str, Any]:
    """His yes or no to a held press: the yes runs the very call that was asked about, once, with
    the rows its question named; a no, or a yes past `HOLD_S`, lets it go and nothing runs. A
    second answer gives back the first one's outcome. Another user's press is not found."""
    presses = _coll(PRESSES)
    row = presses.find_one({"_id": press_id, "board": board_id}) if presses is not None else None
    if row is None:
        raise BoardError("missing", said="", boards="")
    if row.get("state") != "held":
        return _answered(row)
    at = row["at"] if row["at"].tzinfo else row["at"].replace(tzinfo=timezone.utc)
    late = _base.now() - at > timedelta(seconds=HOLD_S)
    state = "running" if yes and not late else "let_go" if yes else "no"
    # Its question goes with the claim: a yes sent twice hears «still on it», never the question again.
    claimed = presses.find_one_and_update({"_id": press_id, "state": "held"},
                                          {"$set": {"state": state}, "$unset": {"outcome": ""}},
                                          return_document=ReturnDocument.AFTER)
    if claimed is None:
        return _answered(presses.find_one({"_id": press_id}) or {})
    if state != "running":
        outcome = {"done": False, "reply": _say("board_press_late" if late else "board_press_no")}
    else:
        board = get(board_id) or {}
        label = next((b["button"]["label"] for b in buttons(board.get("spec") or {}) if b["piece"] == row["piece"]),
                     row.get("tool", ""))
        result, turn = _run(user_id, label, row["tool"], row.get("args") or {}, confirmed=True,
                            held_ids=list(row.get("ids") or []) or None)
        outcome = _outcome(result, turn, label)
        state = "yes"
        presses.update_one({"_id": press_id}, {"$set": {"turn": turn}})
    presses.update_one({"_id": press_id}, {"$set": {"state": state, "outcome": outcome}})
    return outcome

"""A page's description checked (`clean_spec`: its pieces, their sources and buttons) and shown by
names (`named`). Split from `boards`, which keeps the page's row."""

from __future__ import annotations

import json
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from app import config
from app.blocks import table_query, tables, table_fields
from app.blocks.boards import BOARD_ICONS, BUTTON_TOOLS, PIECES, ROW, SCHEMA, BoardError, _say, piece_said
from app.blocks.table_fields import TableError
from app.brain.matching import match_key, match_rows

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
        return table_fields.field_of(t, ref)["id"]
    except TableError as exc:
        raise BoardError("bad_binding", piece=piece, why=exc.message()) from None


def _bound(t: Mapping[str, Any], spec: Dict[str, Any], piece: str) -> None:
    """The table's own check of a query (`clean_query`): what it refuses, the page refuses."""
    try:
        table_query.clean_query(t, spec)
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
        x = table_fields.field_of(t, _field_id(t, _need(src, "x", piece), "x", piece))
        op = _one_of(_need(src, "op", piece), _CHART_OPS, "op", piece)
        kept.update(x=x["id"], op=op)
        if "y" in src:
            y = table_fields.field_of(t, _field_id(t, src["y"], "y", piece))
            if y["type"] not in ("number", "rating"):
                raise BoardError("bad_field", field=y["name"], type=table_fields.type_name(y["type"]))
            kept["y"] = y["id"]
        elif op != "count":
            raise BoardError("missing_key", part="y", piece=piece)
    if kind == "rating":
        f = table_fields.field_of(t, _field_id(t, _need(src, "field", piece), "field", piece))
        if f["type"] != "rating":
            raise BoardError("bad_rating_field", field=f["name"], type=table_fields.type_name(f["type"]))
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
        return table_fields.field_of(t, fid, every=True)["name"]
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

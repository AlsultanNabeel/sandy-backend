"""A page worked out when it is opened (`resolve`): each piece's numbers read from its source, as
the chat reads them, and the line that says when (`stamp`). Split from `boards`."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional

from pymongo.errors import PyMongoError

from app import config
from app.blocks import table_query, tables, table_fields
from app.blocks.board_spec import _field_name, _query_of
from app.blocks.boards import BUTTON_TOOLS, _coll, _say
from app.blocks.table_fields import TableError

logger = logging.getLogger(__name__)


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
            self.rows[t["id"]] = table_query._read_all(t)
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
        q = table_query.clean_query(t, {k: v for k, v in _query_of(src).items() if k != "columns"})
        found = table_query.select(t, q, clean=True, rows=reads.rows_of(t))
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
        return {"data": {"value": avg, "max": fields[src["field"]].get("max") or table_fields.RATING_MAX,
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
    from app.features import users_store
    from app.utils.time import USER_TZ
    from app.utils.user_profiles import current_user_id
    src = p["source"]
    mine = users_store.get_currency(current_user_id() or "")
    since, until = W.period_range(src.get("period") or "month")
    total, by = 0.0, {}
    for e in entries.each_in_range("expense", since=since, until=until):
        amount = (e.get("data") or {}).get("amount")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not entries.in_currency(e["data"], mine):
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
        value = table_fields.whole(round(total, 2))
        return {"data": {"value": value, "unit": p.get("unit"), "alert": _alert(p.get("alert"), value)}}
    points = [{"x": k if src["by"] == "day" else _say(f"board_category_{k}") if f"board_category_{k}" in _phrases()
               else k, "y": table_fields.whole(round(v, 2))} for k, v in sorted(by.items())]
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
    his log's place when it reads his spending, the language, the tables' switch and his day. Read from
    two fields a table and one result row, never a row of data: the page's ETag."""
    from app import notify
    from app.blocks import events
    from app.utils import flags
    from app.utils.time import USER_TZ
    # The day on his clock: «this week», «this month» and «today» read other rows after midnight.
    parts: List[Any] = [board.get("id"), board.get("rev"), language, flags.on(tables.SWITCH, user_id),
                        datetime.now(USER_TZ).date().isoformat()]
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
            parts.append(("log", events.last_seq()))
    return hashlib.sha256(json.dumps(parts, default=str).encode("utf-8")).hexdigest()[:20]

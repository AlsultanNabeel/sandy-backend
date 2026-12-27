"""Reading his table: one function for the tool, the routes, a task's check and a page
(`clean_query` checks what is asked, `select` reads it). Split from `tables`, which keeps the
table and its rows."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Mapping, Optional, Tuple

from pymongo.errors import PyMongoError

from app import config
from app.blocks.table_fields import TableError, clean_value, field_of, whole
from app.blocks.tables import AGGREGATES, OPS, PERIOD_WORDS, READ_MS, ROWS, _coll
from app.brain.matching import match_key

# ── reading: one function for the tool, the routes, a task's check and a page ─

def _range(field: Mapping[str, Any], raw: Any) -> Tuple[Any, Any]:
    """A value as [low, high]: a number its own; a date its day, or the whole of a period
    named («week», «month»)."""
    if field["type"] == "date":
        word = str(raw or "").strip().lower()
        if word in PERIOD_WORDS:
            return _period(word)
        day = clean_value({**field, "required": True}, raw)
        return day, day
    value = clean_value({**field, "required": True}, raw)
    return value, value


def _period(word: str) -> Tuple[str, str]:
    """The whole of a named period in his calendar, from its first day to its last: «this week»
    is Saturday to Friday, ahead of today too."""
    from app.utils.time import USER_TZ

    today = datetime.now(USER_TZ).date()
    if word in ("today", "yesterday", "tomorrow"):
        day = today + timedelta(days={"today": 0, "yesterday": -1, "tomorrow": 1}[word])
        return day.isoformat(), day.isoformat()
    if word.endswith("week"):
        start = today - timedelta(days=(today.weekday() - 5) % 7)
        start += timedelta(days={"week": 0, "last_week": -7, "next_week": 7}[word])
        return start.isoformat(), (start + timedelta(days=6)).isoformat()
    if word == "year":
        return date(today.year, 1, 1).isoformat(), date(today.year, 12, 31).isoformat()
    month = today.replace(day=1)
    if word == "last_month":
        month = (month - timedelta(days=1)).replace(day=1)
    elif word == "next_month":
        month = (month + timedelta(days=32)).replace(day=1)
    end = (month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return month.isoformat(), end.isoformat()


def _many(raw: Any) -> List[Any]:
    if isinstance(raw, (list, tuple)):
        return list(raw)
    return [v for v in re.split(r"[،,|]", str(raw or "")) if v.strip()]


def clean_query(table: Mapping[str, Any], spec: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """{where, sort, limit, columns, aggregate} checked against the table (fields that exist,
    operations it knows, values of the right type), with every field as its id: what a task
    keeps as its check and a page as its binding. TableError otherwise."""
    spec = dict(spec or {})
    out: Dict[str, Any] = {"where": [], "sort": [], "limit": None, "columns": [], "aggregate": None}
    for cond in spec.get("where") or []:
        if not isinstance(cond, Mapping):
            continue
        f = field_of(table, cond.get("field"))
        op = str(cond.get("op") or "").strip().lower()
        if op not in OPS:
            raise TableError("bad_query", got=op, ops=", ".join(OPS))
        clean: Dict[str, Any] = {"field": f["id"], "op": op}
        than = cond.get("than_field")
        if than in (None, "") and f["type"] in ("number", "date", "rating") and isinstance(cond.get("value"), str):
            # «الكمية أقل من الحد الأدنى» sent as a value: another of his fields is that field.
            named_field = next((x for x in table.get("fields") or [] if x["id"] != f["id"] and (
                match_key(x["name"]) == match_key(cond["value"]))), None)
            than = named_field["id"] if named_field else None
        if than not in (None, ""):
            other = field_of(table, than)
            if op not in ("eq", "ne", "lt", "lte", "gt", "gte"):
                raise TableError("bad_query", got=op, ops="eq, ne, lt, lte, gt, gte")
            clean["than_field"] = other["id"]
        elif op == "contains":
            clean["value"] = str(cond.get("value") or "").strip()
        elif op == "in":
            clean["value"] = [_range(f, v)[0] for v in _many(cond.get("value"))]
        elif op == "between":
            clean["value"] = [_range(f, cond.get("value"))[0], _range(f, cond.get("to") or cond.get("value"))[1]]
        elif op not in ("empty", "not_empty"):
            clean["value"] = list(_range(f, cond.get("value")))
        out["where"].append(clean)
    for s in spec.get("sort") or []:
        s = s if isinstance(s, Mapping) else {"field": s}
        out["sort"].append({"field": field_of(table, s.get("field"))["id"], "desc": bool(s.get("desc"))})
    if spec.get("limit") not in (None, ""):
        try:
            out["limit"] = max(1, min(int(spec["limit"]), config.TABLE_ROWS_MAX))
        except (TypeError, ValueError):
            raise TableError("bad_query", got=str(spec["limit"]), ops="limit") from None
    out["columns"] = [field_of(table, c)["id"] for c in spec.get("columns") or []]
    agg = spec.get("aggregate")
    if isinstance(agg, Mapping) and agg.get("op"):
        op = str(agg["op"]).strip().lower()
        if op not in AGGREGATES:
            raise TableError("bad_query", got=op, ops=", ".join(AGGREGATES))
        clean_agg: Dict[str, Any] = {"op": op}
        if op != "count" or agg.get("field"):
            f = field_of(table, agg.get("field"))
            if op in ("sum", "avg") and f["type"] not in ("number", "rating"):
                raise TableError("not_a_number_field", field=f["name"])
            clean_agg["field"] = f["id"]
        if agg.get("times") not in (None, ""):
            # A total of two of his numbers in each row («the stock's value»): each row's product,
            # then the op. Worked out here, never by the model.
            other = field_of(table, agg["times"])
            if op not in ("sum", "avg", "min", "max") or other["type"] not in ("number", "rating"):
                raise TableError("not_a_number_field", field=other["name"])
            clean_agg["times"] = other["id"]
        if agg.get("group_by"):
            clean_agg["group_by"] = field_of(table, agg["group_by"])["id"]
        out["aggregate"] = clean_agg
    return out


def _cmp_key(value: Any) -> Any:
    return match_key(value) if isinstance(value, str) else value


def _holds(cond: Mapping[str, Any], values: Mapping[str, Any], fields: Dict[str, Dict[str, Any]]) -> bool:
    x = values.get(cond["field"])
    op = cond["op"]
    if op == "empty":
        return x in (None, "")
    if op == "not_empty":
        return x not in (None, "")
    if x in (None, ""):
        return op == "ne"
    if op == "contains":
        return match_key(cond["value"]) in match_key(str(x))
    if "than_field" in cond:
        y = values.get(cond["than_field"])
        if y in (None, ""):
            return False
        lo = hi = y
    elif op == "in":
        return _cmp_key(x) in {_cmp_key(v) for v in cond["value"]}
    else:
        lo, hi = cond["value"]
    x, lo, hi = _cmp_key(x), _cmp_key(lo), _cmp_key(hi)
    try:
        return {"eq": lambda: lo <= x <= hi, "ne": lambda: not lo <= x <= hi, "lt": lambda: x < lo,
                "lte": lambda: x <= hi, "gt": lambda: x > hi, "gte": lambda: x >= lo,
                "between": lambda: lo <= x <= hi}[op]()
    except TypeError:          # a value of another type, kept from before its field changed
        return False


def _read_all(table: Mapping[str, Any]) -> List[Dict[str, Any]]:
    rows = _coll(ROWS)
    if rows is None:
        return []
    try:
        return list(rows.find({"table": table["id"], "expire_at": None},
                              {"user_id": 0}).sort("created_at", 1).limit(config.TABLE_ROWS_MAX)
                    .max_time_ms(READ_MS))
    except PyMongoError as exc:
        raise TableError("busy") from exc


def _number_of(values: List[Any]) -> List[float]:
    return [float(v) for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]


def _product(a: Any, b: Any) -> Optional[float]:
    """Two numbers of one row multiplied; None when either is missing (that row adds nothing)."""
    nums = _number_of([a, b])
    return nums[0] * nums[1] if len(nums) == 2 else None


def _aggregate(op: str, values: List[Any]) -> Any:
    if op == "count":
        return len([v for v in values if v not in (None, "")])
    if op in ("min", "max"):
        kept = [v for v in values if v not in (None, "")]
        try:
            return (min if op == "min" else max)(kept) if kept else None
        except TypeError:
            kept = _number_of(kept)
            return (min if op == "min" else max)(kept) if kept else None
    nums = _number_of(values)
    if not nums:
        return None
    total = math.fsum(nums)
    return whole(total if op == "sum" else total / len(nums))


def select(table: Mapping[str, Any], spec: Optional[Mapping[str, Any]], *,
           clean: bool = False, rows: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """The rows the query asks for, filtered, sorted and cut, or the number it asks for, worked
    out here: {rows, count} or {aggregate, value} or {aggregate, groups: [{key, value, count}]}.
    ``clean`` when ``spec`` already went through `clean_query`; ``rows`` the table already read
    whole (`_read_all`), so a page's pieces on one table read it once."""
    q = dict(spec or {}) if clean else clean_query(table, spec)
    fields = {f["id"]: f for f in table.get("fields") or []}
    rows = [r for r in (_read_all(table) if rows is None else rows)
            if all(_holds(c, r.get("values") or {}, fields) for c in q.get("where") or [])]
    agg = q.get("aggregate")
    if agg:
        fid = agg.get("field")

        def value_of(group: List[Dict[str, Any]]) -> Any:
            if agg["op"] == "count" and not fid:
                return len(group)
            if agg.get("times"):
                return _aggregate(agg["op"], [_product((r.get("values") or {}).get(fid),
                                                       (r.get("values") or {}).get(agg["times"]))
                                              for r in group])
            return _aggregate(agg["op"], [(r.get("values") or {}).get(fid) for r in group])

        if not agg.get("group_by"):
            return {"aggregate": agg, "value": value_of(rows), "count": len(rows)}
        groups: Dict[Any, List[Dict[str, Any]]] = {}
        for r in rows:
            groups.setdefault((r.get("values") or {}).get(agg["group_by"]), []).append(r)
        return {"aggregate": agg, "groups": [
            {"key": k, "value": value_of(g), "count": len(g)}
            for k, g in sorted(groups.items(), key=lambda kv: (kv[0] is None, str(_cmp_key(kv[0]))))]}
    for s in reversed(q.get("sort") or []):
        present = [r for r in rows if (r.get("values") or {}).get(s["field"]) not in (None, "")]
        missing = [r for r in rows if (r.get("values") or {}).get(s["field"]) in (None, "")]
        try:
            present.sort(key=lambda r: _cmp_key(r["values"][s["field"]]), reverse=s["desc"])
        except TypeError:
            present.sort(key=lambda r: str(r["values"][s["field"]]), reverse=s["desc"])
        rows = present + missing
    count = len(rows)
    if q.get("limit"):
        rows = rows[:q["limit"]]
    columns = q.get("columns") or []
    shown = [{"id": r["_id"], "text": r.get("text", ""),
              "values": {k: v for k, v in (r.get("values") or {}).items()
                         if k in fields and (not columns or k in columns)}} for r in rows]
    return {"rows": shown, "count": count}


def named(table: Mapping[str, Any], values: Mapping[str, Any]) -> Dict[str, Any]:
    """{field id: value} as he names them: {his field name: value}."""
    fields = {f["id"]: f["name"] for f in table.get("fields") or []}
    return {fields[k]: v for k, v in values.items() if k in fields}

"""TABLES, the fourth block (phase three, owner, 6 Dec 2026): a table of anything he names, its
fields his words, its rows his data. Nothing here names a field of work: a shop's stock, a
freelancer's clients and a student's projects are the same code with other names.

  sandy_tables      {_id, user_id, name, name_key, fields: [{id, name, type, options?, unit?,
                     max?, required?}], key_field, pinned, next_field, version, history: [{version,
                     name, fields, key_field, at}], rev, rows, lang, created_at, updated_at,
                     deleted_at, expire_at}
  sandy_table_rows  {_id, user_id, table, values: {field id: value}, text, text_key,
                     created_at, updated_at, expire_at}

A field's id (`f1`, `f2`…) never changes and is never given again: its name is only a label,
so a rename touches no row, no task and no page. A dropped field leaves the fields only; its
values stay on the rows until a version brings it back. `text` is the key field's value, written
by the store, so the log, undo and the matching name a row as they name any other.

Every write goes through `_base.write` (its event in the same transaction, the turn's journal,
the undo log); `written` keeps the table's `rev` (one up with every write to it or its rows)
and `rows` in that same transaction. Values are kept as they are, not sealed, like a list's:
a search and a sum read them. Every value goes through `clean_value`, every query through
`clean_query`, every read through `select`: the tools, the routes, a task's check and phase
four's pages ask the same functions.
"""

from __future__ import annotations

import csv
import io
import logging
import math
import re
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from pymongo.errors import PyMongoError

from app import config
from app.blocks import _base
from app.brain.matching import match_key, match_rows

logger = logging.getLogger(__name__)

TABLES, ROWS = _base.TABLES, _base.TABLE_ROWS
SWITCH = "tables"
TYPES = ("text", "number", "date", "choice", "rating")
OPS = ("eq", "ne", "lt", "lte", "gt", "gte", "contains", "in", "between", "empty", "not_empty")
AGGREGATES = ("count", "sum", "avg", "min", "max")
SCHEMA_HISTORY = 20
# A deleted table and its rows wait this long for an undo, then the TTL takes them.
KEEP_DAYS = 7
RATING_MAX = 5
# His word for the grid's fixed column going back to the row's number (`pinned`).
ROW_NUMBER = "#"
# A key field named so is the row's name or title, and is pinned with no word of his (`_pinned`).
_NAMING = {"اسم", "عنوان", "name", "title"}
# Two amounts this close (a share of the larger) are «about the same» (`same_one`).
SAME_AMOUNT = 0.1
YEARS = 10
READ_MS = 3000
# A date compared with a period's name is compared with the whole period.
PERIOD_WORDS = ("today", "yesterday", "tomorrow", "week", "last_week", "next_week", "month",
                "last_month", "next_month", "year")


class TableError(ValueError):
    """Refused, with its phrase (`table_<code>`, in both languages) and its slots; `kind` is what
    the trace and the routes read (bad_type, limit, not_found, exists, guess)."""

    KINDS = {"bad_number": "bad_type", "bad_date": "bad_type", "bad_choice": "guess",
             "bad_choice_none": "bad_type", "bad_rating": "bad_type", "bad_text": "bad_type",
             "required": "bad_type", "bad_field_type": "bad_type", "bad_name": "bad_type",
             "bad_query": "bad_type", "bad_request": "bad_type", "not_a_number_field": "bad_type",
             "limit_tables": "limit", "limit_fields": "limit", "limit_rows": "limit",
             "limit_total": "limit", "limit_call": "limit", "limit_options": "limit",
             "exists": "exists", "field_exists": "exists", "missing": "not_found",
             "no_field": "not_found", "no_row": "not_found", "busy": "busy",
             "no_old_version": "not_found", "key_field": "bad_type"}

    def __init__(self, code: str, **slots: Any):
        super().__init__(code)
        self.code, self.slots = code, slots

    @property
    def kind(self) -> str:
        return self.KINDS.get(self.code, "bad_type")

    def message(self) -> str:
        from app.brain import lang
        return lang.say(f"table_{self.code}", **self.slots)


def init_tables(mongo_db) -> None:
    """The indexes, his own data first; a table's name is his once among his live tables."""
    if mongo_db is None:
        return
    for coll, keys, opts in (
            (TABLES, [("user_id", 1), ("name_key", 1)],
             {"unique": True, "partialFilterExpression": {"name_key": {"$type": "string"}}}),
            (TABLES, [("expire_at", 1)], {"expireAfterSeconds": 0}),
            (ROWS, [("user_id", 1), ("table", 1), ("created_at", 1)], {}),
            (ROWS, [("user_id", 1), ("table", 1), ("text_key", 1)], {}),
            (ROWS, [("expire_at", 1)], {"expireAfterSeconds": 0})):
        try:
            mongo_db[coll].create_index(keys, background=True, **opts)
        except PyMongoError as exc:  # one index never stops the boot
            logger.warning("[tables] index %s on %s skipped: %s", keys, coll, exc)


def _coll(name: str):
    return _base.coll(name)


def _now() -> datetime:
    return _base.now()


# ── values ───────────────────────────────────────────────────────────────────

_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
_NUMBER = re.compile(r"^([+-]?\d+(?:\.\d+)?)\s*(.*)$")
_STARS = re.compile(r"^[⭐★✩☆✭\s️]+$")


def _number(raw: Any, field: Mapping[str, Any]) -> float:
    if isinstance(raw, bool):
        raise TableError("bad_number", field=field["name"], got=str(raw).lower())
    if isinstance(raw, (int, float)):
        if not math.isfinite(raw):
            raise TableError("bad_number", field=field["name"], got=str(raw))
        return float(raw)
    text = str(raw or "").strip().translate(_DIGITS).replace("٫", ".")
    # «١٢٬٠٠٠», «12,000»: a thousands' mark, not a decimal one.
    text = re.sub(r"(?<=\d)[٬,](?=\d{3}\b)", "", text)
    found = _NUMBER.match(text)
    unit = str(field.get("unit") or "").strip()
    if found:
        rest = match_key(found[2])
        # His field's unit, or, with none set, one short word for a unit («10 كيلو», "3 bags").
        if not rest or (rest == match_key(unit) if unit else (
                len(rest) <= 12 and " " not in rest and not re.search(r"\d", rest))):
            return float(found[1])
    raise TableError("bad_number", field=field["name"], got=str(raw).strip())


def _whole(value: float) -> Any:
    return int(value) if float(value).is_integer() else round(value, 6)


def parse_day(raw: Any) -> Optional[date]:
    """A day from ISO or his words, by the code (`when.parse_day`), within ten years of today."""
    from app.brain import when as W

    if isinstance(raw, datetime):
        day: Optional[date] = raw.date()
    elif isinstance(raw, date):
        day = raw
    else:
        day = W.parse_day(str(raw or ""))
    if day is None:
        return None
    today = datetime.now(timezone.utc).date()
    return day if abs((day - today).days) <= YEARS * 366 else None


def _choice(raw: Any, field: Mapping[str, Any]) -> str:
    said = str(raw or "").strip()
    options = [str(o) for o in field.get("options") or []]
    found = match_rows(said, [{"id": o, "text": o} for o in options])
    if found["status"] == "matched" and found.get("tier") != "fuzzy":
        return found["row"]["id"]
    near = found.get("row") or (found.get("matches") or [None])[0]
    if near is not None:
        raise TableError("bad_choice", field=field["name"], got=said, closest=near["id"])
    from app.brain import lang
    raise TableError("bad_choice_none", field=field["name"], got=said,
                     options=lang.say("sep").join(f"«{o}»" for o in options))


def _rating(raw: Any, field: Mapping[str, Any]) -> int:
    top = int(field.get("max") or RATING_MAX)
    text = str(raw if not isinstance(raw, bool) else "").strip()
    if not isinstance(raw, bool) and isinstance(raw, (int, float)):
        value: Optional[float] = float(raw)
    elif text and _STARS.match(text):
        value = float(len(re.findall(r"[⭐★✭]", text)))
    else:
        try:
            value = _number(text, {"name": field["name"]})
        except TableError:
            value = None
    if value is None or not value.is_integer() or not 1 <= value <= top:
        raise TableError("bad_rating", top=top, got=str(raw).strip())
    return int(value)


def clean_value(field: Mapping[str, Any], raw: Any) -> Any:
    """The value as its field keeps it, or TableError with a sentence for him. An empty value
    is None (the field left blank), refused when the field is required."""
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if field.get("required"):
            raise TableError("required", field=field["name"])
        return None
    kind = field.get("type")
    if kind == "number":
        return _whole(_number(raw, field))
    if kind == "date":
        day = parse_day(raw)
        if day is None:
            raise TableError("bad_date", field=field["name"], got=str(raw).strip())
        return day.isoformat()
    if kind == "choice":
        return _choice(raw, field)
    if kind == "rating":
        return _rating(raw, field)
    text = str(raw).strip()
    if len(text) > config.TABLE_VALUE_CHARS:
        raise TableError("bad_text", field=field["name"], n=config.TABLE_VALUE_CHARS)
    return text


# ── fields ───────────────────────────────────────────────────────────────────

def _name(raw: Any) -> str:
    name = " ".join(str(raw or "").split())
    if not name or len(name) > config.TABLE_NAME_CHARS or not match_key(name):
        raise TableError("bad_name", got=name[:80], n=config.TABLE_NAME_CHARS)
    return name


def _field(spec: Mapping[str, Any], field_id: str) -> Dict[str, Any]:
    name = _name(spec.get("name"))
    kind = str(spec.get("type") or "text").strip().lower()
    if kind not in TYPES:
        raise TableError("bad_field_type", field=name, got=kind)
    out: Dict[str, Any] = {"id": field_id, "name": name, "type": kind}
    if kind == "choice":
        options = list(dict.fromkeys(_name(o) for o in _options(spec.get("options"))))
        if not options:
            raise TableError("bad_choice_none", field=name, got="", options="")
        if len(options) > config.TABLE_OPTIONS_MAX:
            raise TableError("limit_options", field=name, n=config.TABLE_OPTIONS_MAX)
        out["options"] = options
    if kind == "number" and str(spec.get("unit") or "").strip():
        out["unit"] = str(spec["unit"]).strip()[:20]
    if kind == "rating":
        top = spec.get("max") or RATING_MAX
        out["max"] = int(top) if str(top).isdigit() and 2 <= int(top) <= 10 else RATING_MAX
    if spec.get("required"):
        out["required"] = True
    return out


def _options(raw: Any) -> List[str]:
    if isinstance(raw, str):
        return [o for o in re.split(r"[،,|\n]", raw) if o.strip()]
    return [str(o) for o in raw or [] if str(o).strip()]


def field_of(table: Mapping[str, Any], ref: Any, *, every: bool = False) -> Dict[str, Any]:
    """A field by its id or his name for it (exact, then contained); ``every`` finds a dropped
    one too, by its id. TableError no_field otherwise."""
    said = str(ref or "").strip()
    fields = list(table.get("fields") or [])
    by_id = next((f for f in fields if f["id"] == said), None)
    if by_id is None and every:
        by_id = next((f for v in table.get("history") or [] for f in v.get("fields") or []
                      if f["id"] == said), None)
    if by_id is not None:
        return by_id
    found = match_rows(said, [{**f, "text": f["name"]} for f in fields])
    if found["status"] == "matched" and found.get("tier") != "fuzzy":
        return {k: v for k, v in found["row"].items() if k != "text"}
    from app.brain import lang
    raise TableError("no_field", table=table.get("name", ""), field=said,
                     fields=lang.say("sep").join(f"«{f['name']}»" for f in fields))


def _own(fields: List[Dict[str, Any]], table: Mapping[str, Any], ref: Any) -> Dict[str, Any]:
    """The field itself in ``fields`` (not a copy), found as `field_of` finds it."""
    found = field_of({"fields": fields, "name": table.get("name", "")}, ref)
    return next(f for f in fields if f["id"] == found["id"])


def type_name(kind: str) -> str:
    from app.brain import lang
    return lang.say(f"table_type_{kind}")


def describe_fields(fields: Iterable[Mapping[str, Any]]) -> str:
    """«الصنف (نص)، الكمية (رقم، كيلو)…», «Item (text), Quantity (number, kg)…»."""
    from app.brain import lang
    said = []
    for f in fields:
        extra = [type_name(f["type"])]
        if f.get("unit"):
            extra.append(f["unit"])
        if f.get("options"):
            extra.append(lang.say("sep").join(f["options"]))
        said.append(lang.say("table_field_line", field=f["name"], what=lang.say("sep").join(extra)))
    return lang.say("sep").join(said)


# ── the table's own row ──────────────────────────────────────────────────────

def _public(doc: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    if doc is None:
        return None
    keep = ("name", "fields", "key_field", "version", "rev", "rows", "lang", "created_at",
            "updated_at", "history")
    pinned = doc["pinned"] if "pinned" in doc else _pinned(doc.get("fields") or [], doc.get("key_field"))
    return {"id": doc["_id"], **{k: doc.get(k) for k in keep}, "pinned": pinned}


def all_tables() -> List[Dict[str, Any]]:
    """His live tables, oldest first."""
    coll = _coll(TABLES)
    if coll is None:
        return []
    try:
        return [_public(d) for d in coll.find({"deleted_at": None}).sort("created_at", 1)
                .max_time_ms(READ_MS)]
    except PyMongoError as exc:
        raise TableError("busy") from exc


def get(table_id: str) -> Optional[Dict[str, Any]]:
    """His live table by its id, or None (another user's is never found)."""
    coll = _coll(TABLES)
    if coll is None or not table_id:
        return None
    try:
        return _public(coll.find_one({"_id": str(table_id), "deleted_at": None}))
    except PyMongoError as exc:
        raise TableError("busy") from exc


def _dropped() -> List[Dict[str, Any]]:
    """His dropped tables still waiting for a step back, newest dropped first, one per name."""
    coll = _coll(TABLES)
    if coll is None:
        return []
    try:
        docs = list(coll.find({"deleted_at": {"$ne": None}}).sort("deleted_at", -1).max_time_ms(READ_MS))
    except PyMongoError as exc:
        raise TableError("busy") from exc
    seen: Dict[str, Dict[str, Any]] = {}
    for d in docs:
        seen.setdefault(match_key(d.get("name") or ""), _public(d))
    return list(seen.values())


def _named(said: str, tables: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    found = match_rows(said, [{**t, "text": t["name"]} for t in tables])
    if found["status"] == "matched" and found.get("tier") != "fuzzy":
        return {k: v for k, v in found["row"].items() if k != "text"}
    return None


def find(ref: Any, *, dropped: bool = False) -> Dict[str, Any]:
    """A table by its id or his name for it (exact, then contained). A near spelling is a guess,
    never used: TableError missing names his tables. With ``dropped`` (a step back, how a dropped
    table comes back) his dropped tables are found too, after the live ones, newest dropped first."""
    said = str(ref or "").strip()
    by_id = get(said) if re.fullmatch(r"[0-9a-f]{32}", said) else None
    if by_id is not None:
        return by_id
    tables = all_tables()
    found = _named(said, tables)
    if found is None and dropped:
        gone = _dropped()
        found = next((t for t in gone if t["id"] == said), None) or _named(said, gone)
    if found is not None:
        return found
    from app.brain import lang
    raise TableError("missing", said=said, tables=lang.say("sep").join(
        f"«{t['name']}»" for t in tables) or lang.say("table_none_yet"))


def _key_field(fields: List[Dict[str, Any]], said: Any) -> str:
    if said:
        return field_of({"fields": fields}, said)["id"]
    first = next((f for f in fields if f["type"] == "text"), fields[0])
    return first["id"]


def _pinned(fields: List[Dict[str, Any]], key_field: Any, said: Any = None) -> str:
    """The field fixed at the grid's side, or "" for the row's number (the owner, 9 Dec 2026): his
    choice (a field, or `ROW_NUMBER`); with none, the key field when it is plainly the row's name or
    title («الاسم», «العنوان», "Name"); else the number."""
    if said == ROW_NUMBER:
        return ""
    if said:
        return field_of({"fields": fields}, said)["id"]
    key = next((f for f in fields if f["id"] == key_field), None)
    if key and key["type"] == "text" and set(match_key(key["name"]).split()) & _NAMING:
        return key["id"]
    return ""


def _unique_names(fields: List[Dict[str, Any]]) -> None:
    seen: Dict[str, str] = {}
    for f in fields:
        key = match_key(f["name"])
        if key in seen:
            raise TableError("field_exists", field=f["name"])
        seen[key] = f["id"]


def _live_name_taken(name: str, but: str = "") -> Optional[Dict[str, Any]]:
    coll = _coll(TABLES)
    doc = coll.find_one({"name_key": match_key(name), "deleted_at": None,
                         **({"_id": {"$ne": but}} if but else {})}) if coll is not None else None
    return _public(doc)


def plan_create(name: Any, fields: Any, key_field: Any = None, pinned: Any = None) -> Dict[str, Any]:
    """The table a create would make, checked, without writing: what the question shows."""
    clean_name = _name(name)
    specs = [f for f in fields or [] if isinstance(f, Mapping)]
    if not specs:
        raise TableError("bad_name", got="", n=config.TABLE_NAME_CHARS)
    if len(specs) > config.TABLE_FIELDS_MAX:
        raise TableError("limit_fields", n=config.TABLE_FIELDS_MAX)
    built = [_field(s, f"f{n}") for n, s in enumerate(specs, start=1)]
    _unique_names(built)
    if _live_name_taken(clean_name):
        raise TableError("exists", name=clean_name)
    coll = _coll(TABLES)
    if coll is not None and coll.count_documents({"deleted_at": None}) >= config.TABLES_MAX:
        raise TableError("limit_tables", n=config.TABLES_MAX)
    key = _key_field(built, key_field)
    return {"name": clean_name, "fields": built, "key_field": key, "pinned": _pinned(built, key, pinned)}


def create(name: Any, fields: Any, key_field: Any = None, *, rows: Any = None,
           doc_id: Optional[str] = None, language: str = "ar", pinned: Any = None) -> Dict[str, Any]:
    """Make his table (and its first rows, all or none), or TableError. The same id again
    (the app's resend) gives back the table it made."""
    coll = _coll(TABLES)
    if coll is None:
        raise TableError("busy")
    if doc_id:
        made = get(doc_id)
        if made is not None:
            return made
    plan = plan_create(name, fields, key_field, pinned)
    now = _now()
    doc = {"_id": doc_id or _base.new_id(), "name": plan["name"], "name_key": match_key(plan["name"]),
           "fields": plan["fields"], "key_field": plan["key_field"], "pinned": plan["pinned"],
           "next_field": len(plan["fields"]) + 1, "version": 1, "history": [], "rev": 1, "rows": 0,
           "lang": language, "created_at": now, "updated_at": now, "deleted_at": None}
    first = list(rows or [])

    def both(session):
        _base.write("created", TABLES, doc["_id"], coll, created=doc, text=doc["name"],
                    apply=lambda s: coll.insert_one(doc, session=s))
        if first:
            add_rows(_public(doc), first)

    try:
        _base.together(coll, both)
    except PyMongoError as exc:
        if "duplicate key" in str(exc).lower():
            raise TableError("exists", name=plan["name"]) from exc
        raise TableError("busy") from exc
    return get(doc["_id"]) or _public(doc)


def _snapshot(doc: Mapping[str, Any]) -> Dict[str, Any]:
    return {"version": doc.get("version", 1), "name": doc.get("name"), "fields": doc.get("fields"),
            "key_field": doc.get("key_field"), "at": _now()}


def plan_change(table: Mapping[str, Any], *, rename: Any = None, add_fields: Any = None,
                rename_fields: Any = None, drop_fields: Any = None, options: Any = None,
                key_field: Any = None, pinned: Any = None) -> Dict[str, Any]:
    """What a change of the fields or the name would make it, checked, without writing:
    {name, fields, key_field, pinned, dropped: [field], added: [field], renamed: [(old, new)]}.
    A pinned field dropped leaves the row's number pinned."""
    fields = [dict(f) for f in table.get("fields") or []]
    out: Dict[str, Any] = {"name": table["name"], "dropped": [], "added": [], "renamed": []}
    if rename:
        out["name"] = _name(rename)
        if match_key(out["name"]) != match_key(table["name"]) and _live_name_taken(out["name"], table["id"]):
            raise TableError("exists", name=out["name"])
    for pair in rename_fields or []:
        f = _own(fields, table, (pair or {}).get("field"))
        new = _name((pair or {}).get("name"))
        out["renamed"].append((f["name"], new))
        f["name"] = new
    for pair in options or []:
        f = _own(fields, table, (pair or {}).get("field"))
        if f["type"] != "choice":
            raise TableError("bad_field_type", field=f["name"], got=f["type"])
        f["options"] = _field({"name": f["name"], "type": "choice",
                               "options": (pair or {}).get("options")}, f["id"])["options"]
    for ref in drop_fields or []:
        f = field_of({"fields": fields, "name": table["name"]}, ref)
        if f["id"] == table.get("key_field") and not key_field:
            raise TableError("key_field", field=f["name"])
        fields = [x for x in fields if x["id"] != f["id"]]
        out["dropped"].append(f)
    n = int(table.get("next_field") or len(fields) + 1)
    for spec in add_fields or []:
        made = _field(spec or {}, f"f{n}")
        n += 1
        fields.append(made)
        out["added"].append(made)
    if not fields:
        raise TableError("key_field", field="")
    if len(fields) > config.TABLE_FIELDS_MAX:
        raise TableError("limit_fields", n=config.TABLE_FIELDS_MAX)
    _unique_names(fields)
    out.update(fields=fields, next_field=n,
               key_field=_key_field(fields, key_field) if key_field else table.get("key_field"))
    kept = table.get("pinned") or ""
    out["pinned"] = (_pinned(fields, out["key_field"], pinned) if pinned else
                     kept if any(f["id"] == kept for f in fields) else "")
    return out


def change(table_id: str, **change_args: Any) -> Dict[str, Any]:
    """Change its name or fields; the version before is kept (`history`). The table after."""
    coll = _coll(TABLES)
    doc = coll.find_one({"_id": table_id, "deleted_at": None}) if coll is not None else None
    if doc is None:
        raise TableError("missing", said=table_id, tables="")
    plan = plan_change(_public(doc) | {"next_field": doc.get("next_field")}, **change_args)
    history = ([*(doc.get("history") or []), _snapshot(doc)])[-SCHEMA_HISTORY:]
    sets = {"name": plan["name"], "name_key": match_key(plan["name"]), "fields": plan["fields"],
            "key_field": plan["key_field"], "pinned": plan["pinned"], "next_field": plan["next_field"],
            "version": int(doc.get("version") or 1) + 1, "history": history, "updated_at": _now()}
    # Only over the version it was planned on: two changes at once never hand out one field id.
    _write_table(coll, table_id, sets, plan["name"], since={"version": doc.get("version"), "deleted_at": None})
    if plan["key_field"] != doc.get("key_field"):
        _retext(table_id, plan["key_field"])
    return get(table_id) or {}


def _write_table(coll, table_id: str, sets: Dict[str, Any], label: str,
                 since: Optional[Dict[str, Any]] = None) -> None:
    """``since``: the table must still be as it was read, or TableError busy and nothing written."""
    def apply(session):
        done = coll.update_one({"_id": table_id, **(since or {})}, {"$set": sets}, session=session)
        if not done.matched_count:
            raise TableError("busy")
        return done

    try:
        _base.write("updated", TABLES, table_id, coll, text=label, apply=apply)
    except PyMongoError as exc:
        if "duplicate key" in str(exc).lower():
            raise TableError("exists", name=sets.get("name", "")) from exc
        raise TableError("busy") from exc


def _retext(table_id: str, key_field: str) -> None:
    """A new key field: every row is named by it now."""
    # بلا سقف: every row of the table (`TABLE_ROWS_MAX` at most).
    _name_rows([r["_id"] for r in _coll(ROWS).find({"table": table_id, "expire_at": None}, {"_id": 1})],
               key_field, None)


def _name_rows(row_ids: List[str], key_field: str, session) -> None:
    """Each row's text from its key field, one write for all the rows that get the same one."""
    rows = _coll(ROWS)
    named: Dict[str, List[str]] = {}
    # بلا سقف: exactly the rows named.
    for r in rows.find({"_id": {"$in": row_ids}}, {"values": 1, "text": 1}, session=session):
        text = _text_of(r.get("values") or {}, key_field)
        if text != r.get("text"):
            named.setdefault(text, []).append(r["_id"])
    for text, ids in named.items():
        rows.update_many({"_id": {"$in": ids}}, {"$set": {"text": text, "text_key": match_key(text)}},
                         session=session)


def drop(table_id: str) -> Dict[str, Any]:
    """The table goes, softly: one event, its rows marked to expire with it; an undo within
    `KEEP_DAYS` brings both back (`written`)."""
    coll = _coll(TABLES)
    doc = coll.find_one({"_id": table_id, "deleted_at": None}) if coll is not None else None
    if doc is None:
        raise TableError("missing", said=table_id, tables="")
    now = _now()
    _write_table(coll, table_id, {"deleted_at": now, "expire_at": now + timedelta(days=KEEP_DAYS),
                                  "name_key": None}, doc["name"])
    return _public(doc) or {}


# ── rows ─────────────────────────────────────────────────────────────────────

def _text_of(values: Mapping[str, Any], key_field: str) -> str:
    value = values.get(key_field)
    return "" if value is None else str(_whole(value) if isinstance(value, float) else value)


def clean_values(table: Mapping[str, Any], pairs: Any, *, partial: bool = False) -> Dict[str, Any]:
    """[{field, value}] (or {field: value}) as {field id: clean value}. A required field left
    out of a whole row is refused."""
    items = pairs.items() if isinstance(pairs, Mapping) else [
        ((p or {}).get("field"), (p or {}).get("value")) for p in pairs or [] if isinstance(p, Mapping)]
    out: Dict[str, Any] = {}
    for ref, raw in items:
        f = field_of(table, ref)
        out[f["id"]] = clean_value(f, raw)
    if not partial:
        for f in table.get("fields") or []:
            if f.get("required") and out.get(f["id"]) is None:
                raise TableError("required", field=f["name"])
    return out


def _rows_left(table: Mapping[str, Any], adding: int) -> None:
    rows = _coll(ROWS)
    if adding > config.TABLE_ROWS_PER_CALL:
        raise TableError("limit_call", n=config.TABLE_ROWS_PER_CALL)
    here = rows.count_documents({"table": table["id"], "expire_at": None})
    if here + adding > config.TABLE_ROWS_MAX:
        raise TableError("limit_rows", name=table["name"], n=config.TABLE_ROWS_MAX)
    if rows.count_documents({"expire_at": None}) + adding > config.TABLE_ROWS_TOTAL_MAX:
        raise TableError("limit_total", n=config.TABLE_ROWS_TOTAL_MAX)


def row(table: Mapping[str, Any], row_id: str) -> Optional[Dict[str, Any]]:
    rows = _coll(ROWS)
    doc = rows.find_one({"_id": str(row_id), "table": table["id"], "expire_at": None}) if (
        rows is not None and row_id) else None
    return _row_out(doc)


def rows_of(table: Mapping[str, Any], row_ids: List[str]) -> List[Dict[str, Any]]:
    """Its rows with these ids, in their order; one that is not there is left out."""
    ids = list(dict.fromkeys(str(i) for i in row_ids if i))
    rows = _coll(ROWS)
    if rows is None or not ids:
        return []
    # بلا سقف: exactly the rows named.
    found = {d["_id"]: d for d in rows.find({"_id": {"$in": ids}, "table": table["id"], "expire_at": None})}
    return [_row_out(found[i]) for i in ids if i in found]


def _row_out(doc: Optional[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    if doc is None:
        return None
    return {"id": doc["_id"], "text": doc.get("text", ""), "values": dict(doc.get("values") or {}),
            "created_at": doc.get("created_at"), "updated_at": doc.get("updated_at")}


def by_text(table: Mapping[str, Any], text: str) -> List[Dict[str, Any]]:
    """His rows named ``text`` exactly (by `text_key`)."""
    rows = _coll(ROWS)
    key = match_key(text)
    if rows is None or not key:
        return []
    return [_row_out(d) for d in rows.find({"table": table["id"], "text_key": key, "expire_at": None})]


def _day_of(at: Any) -> str:
    """The day of a time on his clock (now when there is none)."""
    from app.utils.time import USER_TZ
    at = at if isinstance(at, datetime) else _now()
    return (at if at.tzinfo else at.replace(tzinfo=timezone.utc)).astimezone(USER_TZ).date().isoformat()


def _about(a: Any, b: Any) -> bool:
    """Two amounts «about the same»: within `SAME_AMOUNT` of the larger; none on both sides is."""
    if a is None or b is None:
        return a is None and b is None
    if isinstance(a, bool) or isinstance(b, bool) or not all(isinstance(x, (int, float)) for x in (a, b)):
        return a == b
    return abs(a - b) <= SAME_AMOUNT * max(abs(a), abs(b))


def same_one(table: Mapping[str, Any], values: Mapping[str, Any], there: Mapping[str, Any]) -> bool:
    """Whether a new row named as one already there is that one. A row with a day in it is a thing
    that happened (spending, a visit): only one of the same day (a row's own, else the day it was
    written: today for the new one) with about the same numbers is the same, so a payment at the
    pharmacy today is not yesterday's (9 Dec 2026, the owner's rule). Rows with no day on either
    side (stock, a contact) are their name."""
    old = there.get("values") or {}
    days = [f["id"] for f in table.get("fields") or [] if f["type"] == "date"
            and (old.get(f["id"]) is not None or values.get(f["id"]) is not None)]
    if not days:
        return True
    if any((values.get(fid) or _day_of(None)) != (old.get(fid) or _day_of(there.get("created_at")))
           for fid in days):
        return False
    return all(_about(values.get(f["id"]), old.get(f["id"]))
               for f in table.get("fields") or [] if f["type"] == "number")


def add_rows(table: Mapping[str, Any], rows_in: Any, ids: Optional[List[str]] = None,
             anyway: bool = False) -> Dict[str, Any]:
    """Add rows ([{field, value}] each), all or none: {added: [row], existing: [row]}. A row
    named as one already there (its key field), and the same one by `same_one`, is not added
    twice unless ``anyway`` (he said it is another); an id the app sent again gives back the
    row it made."""
    rows = _coll(ROWS)
    if rows is None:
        raise TableError("busy")
    cleaned = [clean_values(table, r) for r in rows_in or []]
    ids = list(ids or [])
    out: Dict[str, List[Dict[str, Any]]] = {"added": [], "existing": []}
    new: List[Dict[str, Any]] = []
    for n, values in enumerate(cleaned):
        given = str(ids[n]) if n < len(ids) and ids[n] else ""
        again = row(table, given) if given else None
        text = _text_of(values, table["key_field"])
        key = match_key(text)
        if again is not None:
            out["existing"].append(again)
            continue
        if key and not anyway:
            there = next((r for r in by_text(table, text) if same_one(table, values, r)), None)
            if there is not None:
                out["existing"].append(there)
                continue
            if any(d["text_key"] == key and same_one(table, values, d) for d in new):
                continue
        now = _now()
        new.append({"_id": given or _base.new_id(), "table": table["id"], "values": values,
                    "text": text, "text_key": key, "created_at": now, "updated_at": now})
    if not new:
        return out
    _rows_left(table, len(new))

    def each(session):
        for doc in new:
            _base.write("created", ROWS, doc["_id"], rows, created=doc, text=doc["text"],
                        apply=lambda s, d=doc: rows.insert_one(d, session=s))

    _guarded(rows, each)
    out["added"] = [_row_out(d) for d in new]
    return out


def _guarded(handle, fn) -> Any:
    try:
        return _base.together(handle, fn)
    except PyMongoError as exc:
        raise TableError("busy") from exc


def update_rows(table: Mapping[str, Any], row_ids: List[str], *, set_values: Any = None,
                add_values: Any = None) -> List[Dict[str, Any]]:
    """``set_values`` puts a value; ``add_values`` adds to a number (a minus takes away) in the
    database itself (`$inc`), so two at once both count and the model never adds. The rows after."""
    rows = _coll(ROWS)
    sets = clean_values(table, set_values or [], partial=True)
    incs = clean_values(table, add_values or [], partial=True)
    for fid in incs:
        f = field_of(table, fid)
        if f["type"] != "number":
            raise TableError("not_a_number_field", field=f["name"])
        if incs[fid] is None:
            raise TableError("bad_number", field=f["name"], got="")
    ids = [r["id"] for r in rows_of(table, row_ids)]
    if not ids:
        raise TableError("no_row", said="")
    update: Dict[str, Any] = {"$set": {"updated_at": _now(), **{f"values.{k}": v for k, v in sets.items()}}}
    if incs:
        update["$inc"] = {f"values.{k}": v for k, v in incs.items()}

    def changed(session):
        # A number left blank is nothing yet: it becomes 0 first, in the same write ($inc
        # refuses a null).
        for k in incs:
            rows.update_many({"_id": {"$in": ids}, f"values.{k}": None}, {"$set": {f"values.{k}": 0}},
                             session=session)
        rows.update_many({"_id": {"$in": ids}}, update, session=session)
        if table["key_field"] in sets or table["key_field"] in incs:
            _name_rows(ids, table["key_field"], session)

    _guarded(rows, lambda _s: _base.write_rows("updated", ids, rows, changed))
    return rows_of(table, ids)


def delete_rows(table: Mapping[str, Any], row_ids: List[str]) -> List[Dict[str, Any]]:
    """The rows go (each kept seven days for an undo, `changes`). The rows that went."""
    rows = _coll(ROWS)
    targets = rows_of(table, row_ids)
    ids = [r["id"] for r in targets]
    if ids:
        _guarded(rows, lambda _s: _base.write_rows("deleted", ids, rows, lambda s: rows.delete_many(
            {"_id": {"$in": ids}}, session=s)))
    return targets


def rows_written(op: str, before: List[Mapping[str, Any]], session) -> None:
    """`written` for many rows at once: each table's rev and count moved by how many changed."""
    counts = Counter(b.get("table") for b in before if b.get("table"))
    for table_id, n in counts.items():
        _base.coll(TABLES).update_one({"_id": table_id}, {
            "$inc": {"rev": n, "rows": -n if op == "deleted" else 0}, "$set": {"updated_at": _now()}},
            session=session)
    from app.services import schedule_sync
    schedule_sync.changed("table")


def written(name: str, op: str, doc_id: str, before: Optional[Mapping[str, Any]],
            created: Optional[Mapping[str, Any]], session) -> None:
    """Inside the write's own transaction (`_base.write`): the table's `rev` one up, its count of
    rows as it is, a deleted table's rows marked to go with it (and back with it), and his
    phones told."""
    tables = _base.coll(TABLES)
    if name == ROWS:
        table_id = (created or before or {}).get("table")
        if table_id:
            step = {"created": 1, "deleted": -1}.get(op, 0)
            tables.update_one({"_id": table_id}, {"$inc": {"rev": 1, "rows": step},
                                                  "$set": {"updated_at": _now()}}, session=session)
    elif op == "updated":
        rows = _base.coll(ROWS)
        doc = tables.find_one({"_id": doc_id}, {"deleted_at": 1, "expire_at": 1}, session=session) or {}
        if bool(doc.get("deleted_at")) != bool((before or {}).get("deleted_at")):
            rows.update_many({"table": doc_id}, {"$set": {"expire_at": doc.get("expire_at")}}
                             if doc.get("deleted_at") else {"$unset": {"expire_at": ""}}, session=session)
        count = rows.count_documents({"table": doc_id, "expire_at": None}, session=session)
        tables.update_one({"_id": doc_id}, {"$set": {"rev": int((before or {}).get("rev") or 0) + 1,
                                                     "rows": count}}, session=session)
    elif op == "deleted":
        _base.coll(ROWS).update_many({"table": doc_id}, {"$set": {"expire_at": _now()}}, session=session)
    from app.services import schedule_sync
    schedule_sync.changed("table")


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
        op = str(cond.get("op") or "eq").strip().lower()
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
    return _whole(total if op == "sum" else total / len(nums))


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


# ── what uses a field (a task now, a page in phase four) ─────────────────────

def _names_field(args: Any, field_id: str) -> bool:
    if isinstance(args, Mapping):
        return any(_names_field(v, field_id) for v in args.values())
    if isinstance(args, list):
        return any(_names_field(v, field_id) for v in args)
    return args == field_id


def references(table_id: str, field_id: Optional[str] = None) -> List[Dict[str, Any]]:
    """His tasks whose check reads this table (and names this field): [{id, title}]."""
    from app.blocks import tasks
    out = []
    for t in tasks.running():
        probe = (t.get("payload") or {}).get("probe") or {}
        args = probe.get("args") or {}
        if probe.get("tool") == "table_query" and args.get("table") == table_id and (
                field_id is None or _names_field({k: v for k, v in args.items() if k != "table"}, field_id)):
            out.append({"id": t["id"], "title": t.get("text", "")})
    return out


# ── the file ─────────────────────────────────────────────────────────────────

_FORMULA = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: Any) -> Any:
    """A text a spreadsheet would run as a formula («=…», «+…», «-…», «@…») goes out as text,
    behind a «'»; a number stays a number, a minus and all."""
    if value is None:
        return ""
    return f"'{value}" if isinstance(value, str) and value.startswith(_FORMULA) else value


def export_csv(table: Mapping[str, Any], where: Any = None) -> bytes:
    """The rows as CSV in UTF-8 with a BOM (Excel opens Arabic right), his field names on top;
    no cell is a formula (`_cell`)."""
    found = select(table, {"where": where or []})
    fields = table.get("fields") or []
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow([_cell(f["name"]) for f in fields])
    for r in found["rows"]:
        writer.writerow([_cell(r["values"].get(f["id"])) for f in fields])
    return "﻿".encode("utf-8") + out.getvalue().encode("utf-8")


# ── versions: the fields in `history`, the rows in the log ───────────────────

def _changes_of(table_id: str, below: Optional[int], limit: int) -> List[Dict[str, Any]]:
    from app.blocks import events
    coll = _base.coll(events.EVENTS)
    if coll is None:
        return []
    # Its making is no version: a step back from it is a delete, asked as one.
    query: Dict[str, Any] = {"$or": [{"coll": ROWS, "table": table_id},
                                     {"coll": TABLES, "row": table_id, "op": {"$ne": "added"}}]}
    if below is not None:
        query["seq"] = {"$lt": below}
    return list(coll.find(query).sort("seq", -1).limit(limit))


def versions(table: Mapping[str, Any], limit: int = 20) -> Dict[str, Any]:
    """The fields' versions kept, and the newest changes of its rows from the log."""
    return {"fields": [{"version": v.get("version"), "name": v.get("name"), "fields": v.get("fields"),
                        "at": v.get("at")} for v in reversed(table.get("history") or [])],
            "rows": [{"seq": e["seq"], "at": e.get("at"), "op": e.get("op"), "row": e.get("row"),
                      "label": e.get("label"), "before": e.get("before"), "after": e.get("after")}
                     for e in _changes_of(table["id"], None, limit) if e.get("coll") == ROWS]}


# What a step back sets again on the table's own row: what he sees of it.
_TABLE_KEYS = ("name", "fields", "key_field", "pinned", "deleted_at", "expire_at")


def restore_plan(table_id: str, steps: int = 1) -> List[Dict[str, Any]]:
    """The newest changes not yet stepped back from (a table deleted is found by its id too):
    each «restore» goes one step further, until something new is changed."""
    coll = _coll(TABLES)
    doc = coll.find_one({"_id": table_id}) if coll is not None else None
    if doc is None:
        return []
    mark = doc.get("restored") or {}
    newest = _changes_of(table_id, None, 1)
    below = mark.get("below") if newest and mark.get("upto") and newest[0]["seq"] <= mark["upto"] else None
    return _changes_of(table_id, below, max(1, int(steps or 1)))


Move = Tuple[str, Optional[bool], int, Optional[str]]


def _room(moves: Iterable[Move]) -> None:
    """A step back or an undo is refused before it writes when the table it brings back, or
    names again, has a name a newer live table took (`exists`), or when what it brings back (a
    dropped table with its waiting rows, rows put back) would pass a limit, as a new table or
    new rows are: `limit_tables`, `limit_rows`, `limit_total`. ``moves`` are (table id, live
    after or None, rows gained, name after or None), in the order they are made; a limit
    already passed may stay, not grow."""
    tables, rows = _coll(TABLES), _coll(ROWS)
    if tables is None or rows is None:
        return
    seen: Dict[str, Dict[str, Any]] = {}
    for table_id, live, step, name in moves:
        s = seen.get(table_id)
        if s is None:
            doc = tables.find_one({"_id": table_id}, {"name": 1, "deleted_at": 1}) or {}
            was = bool(doc) and not doc.get("deleted_at")
            # A dropped table's rows wait with it, marked to expire: they come back with it.
            n = rows.count_documents({"table": table_id, **({"expire_at": None} if was else {})})
            s = seen[table_id] = {"name": doc.get("name", ""), "was": was, "live": was,
                                  "here": n if was else 0, "n": n}
        if live is not None:
            s["live"] = live
        if name is not None:
            s["name"] = name
        s["n"] += step
    for table_id, s in seen.items():
        if s["live"] and _live_name_taken(s["name"], table_id):
            raise TableError("exists", name=s["name"])
    gained = sum(int(s["live"]) - int(s["was"]) for s in seen.values())
    if gained > 0 and tables.count_documents({"deleted_at": None}) + gained > config.TABLES_MAX:
        raise TableError("limit_tables", n=config.TABLES_MAX)
    for s in seen.values():
        if s["live"] and s["n"] > max(config.TABLE_ROWS_MAX, s["here"]):
            raise TableError("limit_rows", name=s["name"], n=config.TABLE_ROWS_MAX)
    more = sum((s["n"] if s["live"] else 0) - s["here"] for s in seen.values())
    if more > 0 and rows.count_documents({"expire_at": None}) + more > config.TABLE_ROWS_TOTAL_MAX:
        raise TableError("limit_total", n=config.TABLE_ROWS_TOTAL_MAX)


def undo_room(effects: List[Dict[str, Any]]) -> None:
    """`_base.undo`'s check before it writes (`_room`): ``effects`` as it takes them back."""
    rows = _coll(ROWS)
    if rows is None:
        return
    moves: List[Move] = []
    for e in effects:
        before = e.get("before") or {}
        if e.get("coll") == TABLES:
            if e.get("op") == "created":
                moves.append((e["id"], False, 0, None))
            elif before:
                moves.append((e["id"], not before.get("deleted_at"), 0, before.get("name")))
            continue
        there = rows.find_one({"_id": e["id"]}, {"table": 1})
        if e.get("op") == "created" and there is not None:
            moves.append((there["table"], None, -1, None))
        elif e.get("op") == "deleted" and before.get("table") and there is None:
            moves.append((before["table"], None, 1, None))
    _room(moves)


def restore(table_id: str, steps: int = 1) -> List[Dict[str, Any]]:
    """Step back from the changes `restore_plan` names, each through the one write (so a restore
    is in the log and undone like any change). The changes stepped back from; refused before
    anything is written when it would pass a limit (`_room`)."""
    from app.blocks import events
    picked = restore_plan(table_id, steps)
    if not picked:
        raise TableError("no_old_version")
    tables, rows = _coll(TABLES), _coll(ROWS)
    moves: List[Move] = []
    for e in picked:
        if e["coll"] == TABLES:
            was = e.get("before") or {}
            moves.append((table_id, not was["deleted_at"] if "deleted_at" in was else None, 0,
                          was.get("name")))
        elif rows.find_one({"_id": e["row"]}, {"_id": 1}) is None:
            moves.append((table_id, None, 1 if e["op"] == "removed" else 0, None))
        elif e["op"] == "added":
            moves.append((table_id, None, -1, None))
    _room(moves)

    def back(session):
        for e in picked:
            if e["coll"] == TABLES:
                was = {k: v for k, v in (e.get("before") or {}).items() if k in _TABLE_KEYS}
                if "name" in was:
                    was["name_key"] = match_key(was["name"])
                if "deleted_at" in was and was["deleted_at"] is None:
                    doc = tables.find_one({"_id": table_id}, {"name": 1}, session=session) or {}
                    was["name_key"] = match_key(was.get("name") or doc.get("name", ""))
                    was["expire_at"] = None
                if was:
                    _base.write("updated", TABLES, table_id, tables, text=str(was.get("name") or ""),
                                apply=lambda s, w=was: tables.update_one({"_id": table_id}, {"$set": w},
                                                                         session=s))
                continue
            row_id = e["row"]
            if e["op"] == "added":
                _base.write("deleted", ROWS, row_id, rows,
                            apply=lambda s, i=row_id: rows.delete_one({"_id": i}, session=s))
            elif e["op"] == "removed":
                was = dict(e.get("before") or {})
                values = dict(was.get("values") or {})
                text = str(was.get("text") or "")
                doc = {"_id": row_id, "table": table_id, "values": values, "text": text,
                       "text_key": match_key(text), "created_at": was.get("created_at") or _now(),
                       "updated_at": _now()}
                if rows.find_one({"_id": row_id}, {"_id": 1}, session=session) is None:
                    _base.write("created", ROWS, row_id, rows, created=doc, text=text,
                                apply=lambda s, d=doc: rows.insert_one(d, session=s))
            else:
                was = {k: v for k, v in (e.get("before") or {}).items() if k in ("values", "text")}
                if "text" in was:
                    was["text_key"] = match_key(str(was["text"] or ""))
                if was:
                    _base.write("updated", ROWS, row_id, rows,
                                apply=lambda s, i=row_id, w=was: rows.update_one({"_id": i}, {"$set": w},
                                                                                 session=s))

    _guarded(tables, back)
    tables.update_one({"_id": table_id}, {"$set": {"restored": {
        "below": min(e["seq"] for e in picked), "upto": events.last_seq()}}})
    return picked

"""A table's fields and what goes in them (`tables`): the field types, a value read as its field's
type or refused in his words, and a field found by the name he says."""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional

from app import config
from app.brain.matching import match_key, match_rows
from app.utils.nlp_normalizer import LATIN_DIGITS

TYPES = ("text", "number", "date", "choice", "rating")
RATING_MAX = 5
# A key field named so is the row's name or title, and is pinned with no word of his (`_pinned`).
NAMING = {"اسم", "عنوان", "name", "title"}
YEARS = 10


class TableError(ValueError):
    """Refused, with its phrase (`table_<code>`, in both languages) and its slots; `kind` is what
    the trace and the routes read (bad_type, limit, not_found, exists, guess)."""

    KINDS = {"bad_number": "bad_type", "bad_date": "bad_type", "bad_choice": "guess",
             "bad_choice_none": "bad_type", "bad_rating": "bad_type", "bad_text": "bad_type",
             "required": "bad_type", "bad_field_type": "bad_type", "bad_name": "bad_type",
             "bad_query": "bad_type", "bad_request": "bad_type", "not_a_number_field": "bad_type",
             "limit_tables": "limit", "limit_fields": "limit", "limit_rows": "limit",
             "limit_total": "limit", "limit_call": "limit", "limit_options": "limit",
             "exists": "exists", "name_taken": "exists", "gone_for_good": "not_found", "field_exists": "exists", "missing": "not_found",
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


_NUMBER = re.compile(r"^([+-]?\d+(?:\.\d+)?)\s*(.*)$")
_STARS = re.compile(r"^[⭐★✩☆✭\s️]+$")


def number_of(raw: Any, field: Mapping[str, Any]) -> float:
    if isinstance(raw, bool):
        raise TableError("bad_number", field=field["name"], got=str(raw).lower())
    if isinstance(raw, (int, float)):
        if not math.isfinite(raw):
            raise TableError("bad_number", field=field["name"], got=str(raw))
        return float(raw)
    text = str(raw or "").strip().translate(LATIN_DIGITS).replace("٫", ".")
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


def whole(value: float) -> Any:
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
            value = number_of(text, {"name": field["name"]})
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
        return whole(number_of(raw, field))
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


def read_name(raw: Any) -> str:
    name = " ".join(str(raw or "").split())
    if not name or len(name) > config.TABLE_NAME_CHARS or not match_key(name):
        raise TableError("bad_name", got=name[:80], n=config.TABLE_NAME_CHARS)
    return name


def new_field(spec: Mapping[str, Any], field_id: str) -> Dict[str, Any]:
    name = read_name(spec.get("name"))
    kind = str(spec.get("type") or "text").strip().lower()
    if kind not in TYPES:
        raise TableError("bad_field_type", field=name, got=kind)
    out: Dict[str, Any] = {"id": field_id, "name": name, "type": kind}
    if kind == "choice":
        options = list(dict.fromkeys(read_name(o) for o in options_of(spec.get("options"))))
        if not options:
            raise TableError("bad_choice_none", field=name, got="", options="")
        if len(options) > config.TABLE_OPTIONS_MAX:
            raise TableError("limit_options", field=name, n=config.TABLE_OPTIONS_MAX)
        out["options"] = options
    if kind == "number" and str(spec.get("unit") or "").strip():
        out["unit"] = str(spec["unit"]).strip()[:20]
    if kind == "rating":
        top = str(spec.get("max") or RATING_MAX).strip().translate(LATIN_DIGITS)
        if top not in map(str, range(2, 11)):
            raise TableError("bad_rating_max", field=name, got=top[:20])
        out["max"] = int(top)
    if spec.get("required"):
        out["required"] = True
    return out


def options_of(raw: Any) -> List[str]:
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


def own_field(fields: List[Dict[str, Any]], table: Mapping[str, Any], ref: Any) -> Dict[str, Any]:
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

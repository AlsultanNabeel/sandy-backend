"""What a tool's call says, read by the tool's own schema before it runs: a yes sent as a word is a
yes and «لأ» a no, a number written «٢» is 2. A value that cannot be read so («maybe», «كتير» steps,
a list where a word goes) refuses the call and names it, so nothing is guessed and nothing breaks.

For the tools of tasks, skills, rules, tables, pages, layout and focus (`_schemas`)."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Dict, Mapping

from app.utils.nlp_normalizer import LATIN_DIGITS

_YES = frozenset({"true", "1", "yes", "on", "نعم", "اه", "آه", "أه", "ايوه", "أيوه"})
_NO = frozenset({"false", "0", "no", "off", "", "none", "null", "لا", "لأ"})


@lru_cache(maxsize=1)
def _schemas() -> Dict[str, Dict[str, Any]]:
    from app.brain import (
        tools_boards,
        tools_focus,
        tools_layout,
        tools_learning,
        tools_skills,
        tools_tables,
        tools_tasks,
    )
    return {s["name"]: s["parameters"] for specs in (
        tools_tasks.TASK_SCHEMAS, tools_skills.SKILL_SCHEMAS, tools_tables.SCHEMAS,
        tools_boards.SCHEMAS, tools_layout.SCHEMAS, tools_focus.SCHEMAS, tools_learning.SCHEMAS) for s in specs}


def _one(value: Any, kind: str, name: str) -> Any:
    if value is None or kind not in ("boolean", "integer", "string"):
        return value
    said = str(value).strip().translate(LATIN_DIGITS).lower()
    if kind == "string":
        if isinstance(value, (list, dict)):
            raise ValueError(f"{name} is one string, not {type(value).__name__}")
        return value
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        if said in _YES or said in _NO:
            return said in _YES
        raise ValueError(f"{name} is true or false, not «{said[:40]}»")
    if said == "":
        return None
    try:
        number = float(said)
        if isinstance(value, bool) or number != int(number):
            raise ValueError
    except (ValueError, OverflowError):
        raise ValueError(f"{name} is a whole number, not «{said[:40]}»") from None
    return int(number)


def _inside(value: Any, spec: Mapping[str, Any], name: str) -> Any:
    """The yeses and numbers inside a list or an object; its words stay as they were sent."""
    if isinstance(value, list):
        return [_inside(v, spec.get("items") or {}, name) for v in value]
    if isinstance(value, dict):
        fields = spec.get("properties") or {}
        return {k: _inside(v, fields.get(k) or {}, k) for k, v in value.items()}
    return _one(value, spec["type"], name) if spec.get("type") in ("boolean", "integer") else value


def read(tool: str, args: Mapping[str, Any]) -> Dict[str, Any]:
    """The call's arguments as its schema means them, or ValueError naming the one that is not."""
    fields = (_schemas().get(tool) or {}).get("properties") or {}
    out = {}
    for name, value in args.items():
        spec = fields.get(name) or {}
        flat = spec.get("type") in ("boolean", "integer", "string")
        out[name] = _one(value, spec["type"], name) if flat else _inside(value, spec, name)
    return out

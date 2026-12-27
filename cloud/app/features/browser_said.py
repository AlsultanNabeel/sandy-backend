"""A fill's page said to him in his language: what will be sent, what is missing and what she left
(`fill_values.summary`, `asked`), its field names and picked options by `fill_meaning.names`. A
name read once is kept on the fill's gate (`names`), so the same field is called the same in every
question, and a field he names back by it is found (`page_name`)."""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from app.brain import fill_meaning, fill_values, lang
from app.features.browser_fast import _off_loop


def _named(gate, words: Iterable[str], user_id: Optional[str]) -> Dict[str, str]:
    new = [w for w in words if w not in gate.names]
    if new:
        gate.names.update(fill_meaning.names(new, user_id))
    return gate.names


def asked_of_him(gate, filled: List[Dict[str, Any]], user_id: Optional[str]) -> str:
    """What she did not write and the page still has empty, asked of him; "" for nothing."""
    has = {fill_values._norm(f.get("field")) for f in filled if str(f.get("value") or "").strip()}
    refused = [r for r in gate.refused if fill_values._norm(r.get("field")) not in has]
    words = [w for r in refused for w in (str(r.get("field") or ""), *(r.get("options") or [])[:fill_values.OPTIONS_SAID])]
    return fill_values.asked(refused, _named(gate, words, user_id)) if refused else ""


def _summed(gate, filled: List[Dict[str, Any]], user_id: Optional[str]) -> str:
    names = _named(gate, fill_values.said_of(filled), user_id)
    return "\n".join(t for t in (fill_values.summary(filled, names), asked_of_him(gate, filled, user_id)) if t)


async def summed(gate, filled: List[Dict[str, Any]], user_id: Optional[str]) -> str:
    """Every field that will be sent with its value, a required empty one said so, then what she
    left for him to give."""
    said = await _off_loop(_summed, gate, filled, user_id)
    return fill_values.summary(filled) if said is None else said


async def listed(gate, fields: List[str], user_id: Optional[str]) -> str:
    """The names of ``fields`` in one line."""
    names = await _off_loop(_named, gate, fields, user_id) or {}
    return lang.say("sep").join(f"«{names.get(f, f)}»" for f in fields)


def page_name(gate, said: str) -> str:
    """The page's own name of the field he called as she shows it (``said`` when it is none)."""
    called = [w for w, name in gate.names.items() if fill_values._norm(name) == fill_values._norm(said)]
    return called[0] if len(called) == 1 else said

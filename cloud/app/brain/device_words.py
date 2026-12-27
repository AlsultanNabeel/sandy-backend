"""What a device was told, in his words: never the payload its board reads («off»,
«NEC:0x77», «text:…»)."""
from __future__ import annotations

import re
from typing import Any, Dict, List

from app.brain import lang

# The words a board knows; each has its phrases (`lang_world`).
_WORDS = ("on", "off", "open", "close", "stop", "pause", "cool", "heat", "dry", "fan", "auto", "dismiss",
          "low", "medium", "high")
_RANGE = re.compile(r"^(-?\d+)\.\.(-?\d+)$")
_BYTES = re.compile(r"^<= (\d+) bytes$")


def value(raw: Any) -> str:
    """One value: «طفي»، «تبريد»، «٤٠», his own word as he wrote it."""
    text = str(raw or "").strip()
    word = text.lower()
    if word in _WORDS:
        return lang.say(f"device_value_{word}")
    if text.lstrip("-").isdecimal():
        return lang.number(text)
    return text.removeprefix("text:")


def allowed(values: List[Any]) -> str:
    """What the device does take, as said to him."""
    out = []
    for v in values:
        between, length = _RANGE.match(str(v)), _BYTES.match(str(v))
        if between:
            out.append(lang.say("device_value_between", low=lang.number(between[1]), high=lang.number(between[2])))
        elif length:
            out.append(lang.say("device_value_shorter"))
        else:
            out.append(value(v))
    return lang.say("sep").join(out) or "—"


def _named(res: Dict[str, Any]) -> str:
    """What was asked of it: a remote's button by the name he gave it, else the value."""
    return value(res.get("button") or res.get("payload"))


def done(label: str, res: Dict[str, Any]) -> str:
    """What just happened to it. ``res`` is `device_store.command_payload`'s answer."""
    payload = str(res.get("payload") or "").strip()
    if payload in ("on", "off", "open", "close", "stop", "pause", "dismiss") and not res.get("button"):
        return lang.say(f"device_{payload}", label=label)
    if payload.startswith("text:"):
        return lang.say("device_wrote", label=label, value=_named(res))
    if res.get("button"):
        return lang.say("device_pressed", label=label, value=_named(res))
    return lang.say("device_level" if payload.isdigit() else "device_set", label=label, value=_named(res))


def to_do(label: str, res: Dict[str, Any]) -> str:
    """What will be done to it at its time: «تطفي الضو»."""
    payload = str(res.get("payload") or "").strip()
    if payload in ("on", "off", "open", "close") and not res.get("button"):
        return lang.say(f"device_do_{payload}", label=label)
    return lang.say("device_do_set", label=label, value=_named(res))


def state(raw: Any) -> str:
    """Its last state for her to read: a remote's code says only that something was sent."""
    text = str(raw or "").strip()
    if re.match(r"^\w+:0x[0-9a-f]+", text, re.I) or text.startswith("raw:"):
        return lang.say("device_state_remote")
    return text.removeprefix("text:")

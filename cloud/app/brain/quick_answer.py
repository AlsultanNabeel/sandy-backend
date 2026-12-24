"""When a tool's own sentence is the whole answer, so no second model call restates it.

`ANSWER_TOOLS` always (a device, a scene, a picture). A plain add or a one-time reminder too
(owner's decision of 24 Dec 2026: the second call was about 2.5 s to say «ضفت حليب» again), but
only when that sentence says all there is to say: his message is one request and no question
(`one_request`), and the call set nothing the sentence leaves out (`_SAID`: a due day, a quantity
or a repeat goes to the model, which says it). What a tool refused or holds for his yes is never
answered here.
"""

from __future__ import annotations

import re
from typing import Any, Dict

ANSWER_TOOLS = frozenset({"device_control", "scene_apply", "room_restore", "image", "work_later", "job_stop"})
# The arguments a plain add's or reminder's sentence covers (`lang.PHRASES` added, scheduled).
_SAID = {"list_add": {"list", "text"}, "schedule": {"kind", "text", "when", "in_minutes"}}
NAMES = ANSWER_TOOLS | set(_SAID)
# A part joined on after the first: «…واعمليلي…», «… and make…», «…، بعدين…». A request
# without one is a single step, with nothing left to go on to.
_JOINED = re.compile(r"[,،;؛]\s*\S|\.\s+\S|(?:^|\s)(?:و\w{2,}|and|then|also|after|ثم|بعدين|كمان)\b", re.I)
# Longer than this it is a story with a request in it, and may hold a second one.
_WORDS = 12


def more_asked(request: str) -> bool:
    words = request.strip().split(maxsplit=1)
    return len(words) > 1 and bool(_JOINED.search(words[1]))


def one_request(message: str) -> bool:
    """Whether the message is one short request: nothing joined on, no line after it, no question."""
    said = message.strip()
    return bool(said) and len(said.split()) <= _WORDS and not re.search(r"[?؟\n]|\bwith\b", said) \
        and not more_asked(said)


def stands(name: str, args: Dict[str, Any], result: Dict[str, Any], single: bool) -> bool:
    """Whether this call's ``reply`` is its whole answer. ``single``: his message is one request
    and nothing else waits to be told."""
    if not result.get("ok") or not result.get("reply"):
        return False
    if name in ANSWER_TOOLS:
        return True
    covered = _SAID.get(name)
    return single and covered is not None and args.get("kind", "reminder") == "reminder" \
        and not any(v for k, v in args.items() if k not in covered)

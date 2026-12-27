"""Which calls of one answer may run together. A sum asked for, a change, and the sum again come
from the model in one step: what reads his data keeps its place before or after what changes it, in
the chat (`loop_steps`) and on a call (`voice_ws/tool_rounds`)."""

from __future__ import annotations

from typing import Callable, List, Optional, Sequence, TypeVar

T = TypeVar("T")

# Tools that read what another tool of the turn may change (a PDF is made of a table as it is then).
READS = frozenset({
    "board_list", "device_state", "fill_status", "listen_sessions", "pdf_make", "person_recall", "photos_find", "recall",
    "rule_list", "self_state", "service_read", "skill_list", "skill_open", "summarize", "table_export",
    "table_list", "table_query", "task_list"})
# Tools that look outside: nothing here changes what they find, so they wait for no one.
OUTSIDE = frozenset({"page_read", "weather", "web_search"})


def batches(calls: Sequence[T], name: Callable[[T], str]) -> List[List[T]]:
    """``calls`` in their order, cut where reading turns to changing or back: each part may run at
    once, after the part before it."""
    out: List[List[T]] = []
    reading: Optional[bool] = None
    for c in calls:
        kind = None if name(c) in OUTSIDE else name(c) in READS
        if not out or None not in (kind, reading) and kind != reading:
            out.append([])
            reading = None
        out[-1].append(c)
        reading = reading if kind is None else kind
    return out

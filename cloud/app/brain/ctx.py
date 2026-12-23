"""What a tool knows about the turn it runs in."""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

# Set while a tool runs (`tools.execute`): what only he may do refuses under it
# (`browser_sites.set_level`).
IN_TOOL: ContextVar[bool] = ContextVar("in_tool", default=False)


@dataclass
class TurnCtx:
    user_id: str
    message: str = ""
    # Read whole, not the chat's capped rows: a task's check (`task_runner`).
    whole: bool = False
    # The conversation's memory thread.
    thread_id: str = ""
    # The change group this turn's writes are kept under (`blocks.changes`), for undo.
    turn_id: str = ""
    source: str = "chat"            # blocks.entries.SOURCES: chat | voice | app
    # Takes the held question before a yes runs it (`loop.run_turn`); None when it is taken already.
    claim: Optional[Callable[[str], bool]] = None
    confirmed: bool = False         # set only when replaying a held action after "yes"
    # On that replay, the rows the question named: the yes acts on these, never a new search.
    held_ids: Optional[List[str]] = None
    with_image: bool = False        # a photo came with this message
    # Things a tool made that are not for the model (image bytes).
    artifacts: Dict[str, Any] = field(default_factory=dict)
    # Every tool call of the turn and its result, in order (`tools.execute`), and the names
    # of those that worked: what the reply may say was done (`honesty`).
    results: List[Tuple[str, Dict[str, Any]]] = field(default_factory=list)
    worked: List[str] = field(default_factory=list)
    # What the turn corrected (row ids) and set for later (device name, command), as the
    # tools resolved them: what a later call of the same turn may not take back (`takeback`).
    corrected: Set[str] = field(default_factory=set)
    for_later: Set[Tuple[str, str]] = field(default_factory=set)
    # The devices a command for later was asked for this turn, set or refused (`takeback`).
    timer_tried: Set[str] = field(default_factory=set)
    # The reminders and timed commands set this turn, by what and when, and the answer each got.
    scheduled: Dict[Tuple[Any, ...], Dict[str, Any]] = field(default_factory=dict)
    # The skills opened this turn (`tools_skills.skill_open`): {id, version, draft, blocked}.
    skills: List[Dict[str, Any]] = field(default_factory=list)
    # On the call, which has no text turn: his words heard so far this turn (the live
    # transcript). Only a tool that acts on his own words alone reads it (`skill_delete`,
    # `task_cancel`).
    heard: str = ""


def needs_confirmation(summary: str, ids: Optional[List[str]] = None, *,
                       destructive: bool = True) -> Dict[str, Any]:
    """A tool's answer when it will not act without a yes; ``ids`` are the rows it names.
    ``destructive`` is False for a yes that takes nothing away and sends nothing out: the hub
    asks once more before the others."""
    out: Dict[str, Any] = {"ok": False, "needs_confirmation": True, "summary": summary}
    if not destructive:
        out["destructive"] = False
    if ids:
        out["ids"] = ids
    return out


def refused(reason: str, **extra: Any) -> Dict[str, Any]:
    return {"ok": False, "error": reason, **extra}

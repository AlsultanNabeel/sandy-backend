"""The scene of real work she plays on the app's call screen (`SandyFigure`,
`ios/SandyApp/Resources/sandy_poses.json`): she looks for it while a search runs, and once her reply
has played she draws the clock of a reminder that was made, or ticks off what was done. Only for a
tool that worked, and never over her words: a scene never delays an answer."""
from __future__ import annotations

from typing import Any, Iterable, Mapping

SEARCHING, REMINDER_ADDED, REMINDER_DONE = "searching", "reminder_added", "reminder_done"
_SEARCHES = frozenset({"web_search", "page_read", "page_browse", "recall", "photos_find", "table_query"})


def while_working(tools: Iterable[str]) -> str:
    """The scene while these tools run, or ""."""
    return SEARCHING if _SEARCHES.intersection(tools) else ""


def of_done(tool: str, args: Mapping[str, Any]) -> str:
    """The scene of a call that worked, or ""."""
    if tool == "schedule":
        return REMINDER_ADDED
    if tool == "list_update" and args.get("done") is True:
        return REMINDER_DONE
    return ""

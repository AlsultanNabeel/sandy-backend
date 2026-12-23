"""What she is busy with, on her face: the radio playing on her, his background jobs running and
the browser working on a site (16 Dec 2026), and a remote's button she waits to learn or has just
saved (`ir_learn`, 20 Dec 2026).

Her screen showed a focus session, a reminder and the call's cards, and nothing of these three,
so a radio playing on her or a job running for minutes left her face as if nothing happened.
Each time one of them starts or ends (`radio_store.start`/`change`, `jobs.start`/`finish`/
`stop_for`/`sweep`, `browser_job._save` with a status and its own direct ends), his online robots
that draw it (`CAPABILITY`, firmware 0.13.14) get the list as it stands on their `busy` service
channel: ``{"lines": ["راديو: مونت كارلو", "بشتغل على: أسعار الطيران"]}``, in his language, at
most `LINES_MAX` lines of at most `LINE_MAX` characters, an empty list when nothing runs. The
board shows one line at a time in a pill above her brows and takes it away on an empty list
(`sandy_commands.c::_handle_busy`). A robot that comes up gets the list as it stands
(`show_on_board`, from `node_store.ingest_status`), so a line left from before it went goes.

The list is read from the rows each time, never kept: a late or repeated message only says again
what is true now.
"""

from __future__ import annotations

import json
import logging
from typing import List

from pymongo.errors import PyMongoError

logger = logging.getLogger(__name__)

CAPABILITY = "screen_busy"
CHANNEL = "busy"
LINES_MAX = 3
# Her pill goes on to a second and third line (firmware 0.13.18), so a line shows whole up to
# this much; the board's buffer holds it with room to spare (128 bytes).
LINE_MAX = 48


def _short(text: str) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= LINE_MAX else text[:LINE_MAX - 1].rstrip() + "…"


def _radio_line(node_id: str, language: str) -> str:
    from app.brain import lang
    from app.features import radio_store
    now = radio_store.playing()
    # Only a station playing on her: one on his phone is not hers to show.
    if not now or now.get("where") != "robot" or str(now.get("node_id") or "") not in ("", node_id):
        return ""
    return lang.say("busy_radio", station=radio_store.name_of(now["station"], language))


def _job_lines() -> List[str]:
    from app.brain import lang
    from app.features import jobs
    return [lang.say("busy_job", title=r.get("title") or "…") for r in jobs.open_jobs()]


def _browser_lines() -> List[str]:
    from app.brain import lang
    from app.features import browser_job
    coll = browser_job._coll()
    if coll is None:
        return []
    # Working: running, or sending on his yes. A fill held for his yes waits on him, his phone
    # asks; a page he took over is his.
    rows = coll.find({"status": {"$in": [browser_job.RUNNING, browser_job.APPROVED]}},
                     {"site": 1}).sort("created_at", -1).limit(LINES_MAX)
    return [lang.say("busy_browser", site=r.get("site") or "…") for r in rows]


def lines_for(node_id: str) -> List[str]:
    """What the current tenant's robot ``node_id`` shows now, in his language, radio first."""
    from app.brain import lang
    from app.utils.user_profiles import current_user_id
    language = lang.for_user(str(current_user_id() or ""))
    with lang.using(language):
        # A remote's button she waits for comes first: he is pointing the remote at her now.
        from app.features import ir_learn
        found = [ir_learn.face_line(node_id), _radio_line(node_id, language), *_browser_lines(),
                 *_job_lines()]
    return [_short(line) for line in found if line][:LINES_MAX]


def _payload(lines: List[str]) -> str:
    return json.dumps({"lines": lines}, ensure_ascii=False, separators=(",", ":"))


def show_on_robots(node_id: str = "") -> int:
    """What the current tenant is busy with, on each of his online robots that draw it;
    ``node_id``: only that board. Only boards he has paired (`node_store.get_node`, scoped) are
    sent to. Never fails what called it: how many faces took it."""
    from app.features import device_store, node_store
    from app.integrations import robot_link
    shown = 0
    try:
        faces = {str((d.get("transport") or {}).get("node_id") or "")
                 for d in device_store.devices_on_output("screen") if d.get("online")}
        client = robot_link.get_robot_link()
        for nid in sorted(n for n in faces if n and (not node_id or n == node_id)):
            node = node_store.get_node(nid)
            if node is None or CAPABILITY not in (node.get("capabilities") or []):
                continue
            shown += bool(client.send_service(f"{nid}/{CHANNEL}", _payload(lines_for(nid))))
    except (PyMongoError, OSError, RuntimeError, KeyError) as exc:  # her face never fails the work
        logger.warning("[RobotBusy] the robot was not told: %s", exc)
    return shown


def show_soon(user_id: str = "") -> None:
    """`show_on_robots` in the background: a robot that does not answer never holds the turn, or
    the work, that changed what she is busy with. ``user_id`` where his scope is not open."""
    from app.utils.thread_pool import submit_latest
    from app.utils.user_profiles import current_user_id
    who = user_id or current_user_id() or ""
    if who:
        submit_latest(("busy", who), lambda: show_for(who), "robot_busy")


def show_for(user_id: str, node_id: str = "") -> int:
    """`show_on_robots` for ``user_id``, from where his scope is not open (a sweep, a stop by
    his id, a board that came up)."""
    from app.utils.user_profiles import active_user_profile_context
    if not user_id:
        return 0
    with active_user_profile_context({"chat_id": user_id, "user_id": user_id,
                                      "permissions": "all", "relation": "user"}):
        return show_on_robots(node_id=node_id)


def show_on_board(node_id: str, user_id: str) -> int:
    """A board of his that has just come up: what runs now, or an empty list."""
    return show_for(user_id, node_id=node_id) if node_id else 0


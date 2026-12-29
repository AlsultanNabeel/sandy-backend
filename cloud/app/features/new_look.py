"""Her new look on the robot: the Sandy who lives inside the screen (`firmware/.../sandy_home.h`).

A robot shows it once he turns its switch on (`new_look`, `node_provision.PART_CATALOGUE`) and says
so in its heartbeat (`new_look_on`). Only then does it get what only that look has, on the `idle`
channel (`ARCHITECTURE_MAP.md` §4.5); every other robot is sent what it always was:

- `wall`: his next reminder, up on her wall, or "" for nothing. With each beat of `idle_life`, and
  at once when a reminder is made, changed or done.
- her scenes of real work (`SCENES`), as they happen: a reminder written on the wall, its check once
  the server has it done, a search and what came of it.

All of it goes in the background and fails nothing: an answer never waits for a scene.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from pymongo.errors import PyMongoError

logger = logging.getLogger(__name__)

# Each scene and how long it may last, ms: a search goes on until what it found takes its place.
SCENES = {"reminder_added": 8000, "reminder_done": 7000, "searching": 25000, "found": 5400,
          "nothing": 5800}


def shown_on(node: Dict[str, Any]) -> bool:
    """The robot ``node`` shows the new look, by its own word."""
    return (node.get("telemetry") or {}).get("new_look_on") is True


def wall(user_id: str, now: datetime) -> str:
    """His next reminder as it hangs there, its hour on a line of its own, or "" for none."""
    from app.features import robot_busy
    from app.features.idle_glances import next_reminder
    from app.utils.time import zone_for
    at, text = next_reminder(now.astimezone(zone_for(user_id)))
    return f"{at.hour % 12 or 12}:{at.minute:02d}\n{robot_busy._short(text)}" if at else ""


def show(scene: str = "", wall_too: bool = False) -> None:
    """``scene`` (one of `SCENES`, or none) now on his robots in the new look (in his scope), and
    with ``wall_too`` what hangs on her wall as it is now: his reminders changed."""
    from app.utils.thread_pool import submit_latest
    from app.utils.user_profiles import current_user_id
    user_id = str(current_user_id() or "")
    if user_id:
        submit_latest(("new_look", scene, wall_too, user_id),
                      lambda: _send(user_id, scene, wall_too), "new_look")


def _still(user_id: str, now: datetime) -> bool:
    """No scenes: he turned her moves off while they talk, or it is his quiet time and he is not
    on a call with her."""
    from app.api.voice_ws import calls
    from app.features import idle_life, notify_prefs
    if idle_life._state().get("talk_off"):
        return True
    return notify_prefs.quiet(notify_prefs.get(user_id), now) and not calls.live(user_id)


def _send(user_id: str, scene: str, wall_too: bool) -> int:
    """How many of his robots took it."""
    from app.features import idle_life, node_store
    from app.integrations import robot_link
    now = datetime.now(timezone.utc)
    sent = 0
    try:
        robots = [n for n in node_store.list_nodes() or [] if n.get("online") and shown_on(n)]
        if not robots:
            return 0
        if scene and _still(user_id, now):
            scene = ""
        if not scene and not wall_too:
            return 0
        out = {"move": scene, "line": "", "ms": SCENES.get(scene, 0), "talk": True}
        if wall_too:
            out["wall"] = wall(user_id, now)
        client = robot_link.get_robot_link()
        text = json.dumps(out, ensure_ascii=False, separators=(",", ":"))
        for node in robots:
            sent += bool(client.send_service(f"{node['node_id']}/{idle_life.CHANNEL}", text))
    except (PyMongoError, OSError, RuntimeError, KeyError) as exc:   # never fails what it shows
        logger.warning("[new_look] his robot was not told: %s", exc)
    return sent

#!/usr/bin/env python3
"""Write the readable table of every app action and how she does it from talk.

The table is made from `cloud/app/brain/surfaces.py`, the one place the inventory is kept (a test
fails when a route has no line there), so it is never written by hand again. Usage:

    python3 scripts/feature_surfaces.py > feature-surfaces.md
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "cloud")]

from app.brain import surfaces  # noqa: E402



def _area(route: str) -> str:
    """A route's first path part after /api, as the group it is listed under."""
    parts = route.split(" ", 1)[1].strip("/").split("/")
    if parts[0] != "api" or len(parts) < 2:
        return parts[0] or "frame"
    return parts[1].split("-")[0]


_SCREEN = """
## What the robot's screen shows

The robot has no buttons; its screen shows state. Her face shows a focus session (ring, time,
rounds, label), a reminder ringing, the call's cards and pictures (`face_show`), her moves between
tasks (`idle_moves`), and a pill of what she is busy with (`robot_busy`): a remote's button she
waits to learn or has just saved, the radio playing on her, the browser working on a site and
each background job. The update screen shows during a firmware update.
"""


def render() -> str:
    rows = sorted(surfaces.ACTIONS.items(), key=lambda kv: (_area(kv[0]), kv[0].split(" ", 1)[1], kv[0]))
    counts = {k: sum(1 for _, (kind, _) in rows if kind == k)
              for k in (surfaces.TOOL, surfaces.STATE, surfaces.APP_ONLY)}
    out = [
        "# Sandy: every app action, and how she does it from talk",
        "",
        "Made by `scripts/feature_surfaces.py` from `cloud/app/brain/surfaces.py`; "
        "`tests/test_every_app_action_has_a_surface.py` fails when a route has no line.",
        "Every tool here is offered in the chat, on the app's call and on the robot's call "
        "(the robot's way in is talking to it), with the same tools.",
        "",
        f"{len(rows)} routes: {counts[surfaces.TOOL]} done by a tool, {counts[surfaces.STATE]} "
        f"read without a tool, {counts[surfaces.APP_ONLY]} kept in the app on purpose (reason given).",
        "",
        "| Area | Action (route) | Chat, call, robot | Note |",
        "|---|---|---|---|",
    ]
    for route, (kind, what) in rows:
        if kind == surfaces.TOOL:
            how, note = ", ".join(f"`{n}`" for n in what), ""
        elif kind == surfaces.STATE:
            how, note = "yes, no tool", what
        else:
            how, note = "app only", what
        out.append(f"| {_area(route)} | `{route}` | {how} | {note} |")
    return "\n".join(out) + "\n" + _SCREEN


if __name__ == "__main__":
    sys.stdout.write(render())

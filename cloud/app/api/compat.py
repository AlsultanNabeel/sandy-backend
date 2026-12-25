"""Which versions of the app and the robot the server serves: the current of each and the one
before it. The one place for that rule (map §2.9b); everything that asks goes through here.

The app says its version as a whole number (`AppInfo.wire` in the app): the `X-Sandy-App`
header on every HTTP call and `app` in the voice socket's hello. The app from before this
said none, so a call without one is that app, `APP_SILENT`. The robot says its firmware
version in the control link's `info` and the manifest's `v`.

A version the server cannot read is served: refusing what it cannot read would lock out a
client over a typo, and the routes' own checks still hold. A newer one is served too.
The OTA manifest and image never ask: an old robot must always be able to fetch its update.
"""
from __future__ import annotations

import threading
import time

from app.features.firmware_store import version_key

APP_CURRENT = 2            # `AppInfo.wire` in the app, its widget and its share extension
APP_PREVIOUS = 1
APP_SILENT = 1             # the app from before versions, which says none: 1 for good
ROBOT_CURRENT = "0.13.25"  # SANDY_FW_VERSION in firmware/brain-core/main/include/config.h
ROBOT_PREVIOUS = "0.13.24"

APP_HEADER = "X-Sandy-App"
APP_HELLO_FIELD = "app"


def app_version(said) -> int | None:
    """The app's version from what it said: none said is `APP_SILENT`, unreadable is None."""
    text = str(said if said is not None else "").strip()
    if not text:
        return APP_SILENT
    return int(text) if text.isascii() and text.isdigit() else None   # not "²" or "٣"


def app_supported(said) -> bool:
    version = app_version(said)
    return version is None or version >= APP_PREVIOUS


def robot_supported(said) -> bool:
    try:
        return version_key(said) >= version_key(ROBOT_PREVIOUS)
    except (TypeError, ValueError):
        return True


# Routes no app calls, so they never ask its version: the robot's update, the firmware
# publish script, RevenueCat, the links in his emails (a browser), the health probe, the
# monitor's report the owner reads by hand.
NOT_THE_APP = (
    "/api/firmware/", "/webhook/", "/api/notify/task/open", "/api/notify/task/stop",
    "/api/notify/email/confirm", "/api/notify/suggestions/open", "/health", "/static/",
    "/api/owner/monitor", "/api/connections/callback", "/api/connections/client.json",
)


def asks_the_app(path: str) -> bool:
    return path.startswith("/api/") and not path.startswith(NOT_THE_APP)


def app_refused(lang_code: str):
    """What an app too old is answered: 426 with the line to show. An app from before
    versions shows any refusal's `message`, so it says this too."""
    from flask import jsonify

    from app.brain import lang
    with lang.using(str(lang_code or "").strip().lower()[:2]):
        return jsonify({"error": "update_app", "message": lang.say("update_app")}), 426


def install(app) -> None:
    from flask import request

    @app.before_request
    def _app_is_served():
        if request.method == "OPTIONS":   # a preflight carries no app's headers
            return None
        if asks_the_app(request.path) and not app_supported(request.headers.get(APP_HEADER)):
            return app_refused(request.headers.get("X-Lang"))
        return None


# A robot is told once per update offered in this long (its own check runs every six hours):
# each reconnect is an `info`, and an `ota` on each would skip its own wait after a failed
# download and fetch the whole image again.
TELL_EVERY_S = 6 * 3600
_told: dict[tuple[str, str], float] = {}
_told_lock = threading.Lock()


def _turned_down(owner: str, node_id: str, offered: str) -> bool:
    """The robot already tried this update and went back on it (`sandy_ota.c`: its event
    `update` `rolled_back` or `buried`, the version tried as its detail): telling it again
    would promise an update that never installs."""
    from app.db import get_db
    from app.features import robot_events
    db = get_db()
    if db is None:
        return False
    # By its owner first: the collection's `user_id+at` index serves it.
    return db[robot_events.COLL].find_one({"user_id": owner, "node_id": node_id, "kind": "update",
                                           "detail": offered,
                                           "why": {"$in": ["rolled_back", "buried"]}}) is not None


def _first_in_a_while(node_id: str, offered: str) -> bool:
    now = time.monotonic()
    with _told_lock:
        if now - _told.get((node_id, offered), -TELL_EVERY_S) < TELL_EVERY_S:
            return False
        _told[(node_id, offered)] = now
        return True


def told_robot_to_update(link, version: str) -> bool:
    """A robot older than the server serves is told with what its code already has: the
    line on its face (`screen` `text:`, in its owner's language) and a check for its update
    now (`ota`). Only when an update waits for it, or the line would promise one that never
    comes. Its update itself never asks a version. True when it was told."""
    if robot_supported(version) or link.limited:
        return False
    from app.brain import lang
    from app.features.firmware_store import manifest_for
    from app.features.node_store import get_node_any_tenant

    owner = str((get_node_any_tenant(link.node_id) or {}).get("user_id") or "")
    offered = str((manifest_for(link.node_id, version) or {}).get("version") or "")
    if not offered or _turned_down(owner, link.node_id, offered):
        return False
    if not _first_in_a_while(link.node_id, offered):
        return False
    with lang.using(lang.for_user(owner)):
        line = lang.say("update_robot")
    link.command("screen", "text:" + line)
    link.command("ota", "")
    return True

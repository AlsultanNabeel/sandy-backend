"""Teaching a remote's button from talk (20 Dec 2026): the window, the save, her face.

The app's device sheet arms the robot's receiver and asks for the caught code itself, so the
phone has to stay on that screen. From the chat and a call (`brain/tools_ir.py`) she answers at
once and he presses after, so the server holds the learn instead: `start` arms the board
(`sandy/node/<id>/ir` "learn", the payload the app sends) and keeps, on his robot's row, which
device and button the next code is for and until when (`WINDOW_S`, the board's own learn
timeout). The board reports what it caught on `ir/learned` (`mqtt_ingest`), and `captured` saves
it under that button (`device_store.learn_ir_button`, the app's own save) inside the window, in
the robot owner's scope. A code outside a window is only the last code, as before.

Her face (`robot_busy`) says which button she waits for while the window is open, then that it
was saved for `SAVED_SHOW_S`; a timer sends the list again when either ends.
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable, Dict, List, Optional

from pymongo.errors import PyMongoError

from app.db import get_db
from app.features import node_store

logger = logging.getLogger(__name__)

# The board stops listening after IR_LEARN_TIMEOUT_MS (`sandy_ir.c`), 20 s.
WINDOW_S = 20
# How long «saved» stays on her face.
SAVED_SHOW_S = 4


def _clock() -> float:
    return time.time()


def _later(seconds: float, fn: Callable[..., Any], *args: Any) -> None:
    """Runs ``fn`` once after ``seconds``, off the request (best effort: a restart drops it, and a
    board that comes up gets the list as it stands anyway)."""
    t = threading.Timer(seconds, fn, args)
    t.daemon = True
    t.start()


def ir_devices() -> List[Dict[str, Any]]:
    """His remotes: `ir` devices that go through one of his robots."""
    from app.features.device_store import get_device, list_devices
    out = []
    for pub in list_devices():
        if pub.get("control_type") == "ir":
            d = get_device(pub["name"])
            if d and str((d.get("transport") or {}).get("node_id") or ""):
                out.append(d)
    return out


def start(device: Dict[str, Any], button: str, user_id: str) -> Dict[str, Any]:
    """Arm his robot to catch ``button`` for ``device``; ``sent`` is whether the board was told."""
    from app.features import robot_busy
    from app.integrations.device_publisher import get_device_publisher
    node_id = str((device.get("transport") or {}).get("node_id") or "").strip()
    button = " ".join(str(button or "").split()).lower()
    if not node_id:
        return {"ok": False, "error": "no_node"}
    if not button:
        return {"ok": False, "error": "bad_button"}
    try:
        sent = bool(get_device_publisher().send_to_topic(f"sandy/node/{node_id}/ir", "learn"))
    except (OSError, RuntimeError) as exc:
        logger.warning("[IrLearn] the robot was not armed: %s", exc)
        sent = False
    if not sent:
        return {"ok": False, "error": "not_sent"}
    coll = node_store._coll()
    if coll is None:
        return {"ok": False, "error": "no_store"}
    until = _clock() + WINDOW_S
    coll.update_one({"node_id": node_id},
                    {"$set": {"ir_learn": {"device": device["name"], "button": button, "until": until}},
                     "$unset": {"ir_saved": ""}})
    robot_busy.show_on_robots(node_id)
    _later(WINDOW_S + 1, window_over, user_id, node_id)
    return {"ok": True, "node_id": node_id, "button": button, "seconds": WINDOW_S}


def window_over(user_id: str, node_id: str) -> None:
    """The window or the «saved» line ended: her face shows what is true now."""
    from app.features import robot_busy
    robot_busy.show_for(user_id, node_id)


def captured(node_id: str, code: str) -> Optional[Dict[str, Any]]:
    """A code his robot caught (from `mqtt_ingest`, no scope open): saved under the armed button
    when a window is open, else None. Saved in the robot owner's scope only."""
    from app.features import robot_busy
    from app.features.device_store import learn_ir_button
    from app.utils.user_profiles import active_user_profile_context
    db = get_db()
    node_id = (node_id or "").strip()
    if db is None or not node_id or not str(code or "").strip():
        return None
    try:
        row = db[node_store._COLL].find_one({"node_id": node_id}, {"user_id": 1, "ir_learn": 1})
    except PyMongoError as exc:
        logger.warning("[IrLearn] robot %s not read: %s", node_id, exc)
        return None
    armed = (row or {}).get("ir_learn") or {}
    user_id = str((row or {}).get("user_id") or "")
    if not user_id or not armed or float(armed.get("until") or 0) < _clock():
        return None
    with active_user_profile_context({"chat_id": user_id, "user_id": user_id,
                                      "permissions": "all", "relation": "user"}):
        r = learn_ir_button(str(armed.get("device") or ""), str(armed.get("button") or ""), code)
    saved = {"device": armed.get("device"), "button": armed.get("button"), "at": _clock(),
             "ok": bool(r.get("ok"))}
    db[node_store._COLL].update_one({"node_id": node_id, "user_id": user_id},
                                    {"$unset": {"ir_learn": ""}, "$set": {"ir_saved": saved}})
    robot_busy.show_for(user_id, node_id)
    _later(SAVED_SHOW_S, window_over, user_id, node_id)
    return r


def face_line(node_id: str) -> str:
    """Her face's line for the current tenant's robot ``node_id``: the button she waits for,
    or the one just saved, else ""."""
    from app.brain import lang
    coll = node_store._coll()
    if coll is None:
        return ""
    try:
        row = coll.find_one({"node_id": node_id}, {"ir_learn": 1, "ir_saved": 1}) or {}
    except PyMongoError:
        return ""
    now = _clock()
    armed = row.get("ir_learn") or {}
    if armed and float(armed.get("until") or 0) >= now:
        return lang.say("busy_ir_learn", button=armed.get("button") or "")
    saved = row.get("ir_saved") or {}
    if saved.get("ok") and now - float(saved.get("at") or 0) <= SAVED_SHOW_S:
        return lang.say("busy_ir_saved", button=saved.get("button") or "")
    return ""

"""Her face answering what happens, with no sound at all (phase nine, `ARCHITECTURE_MAP.md` §2.4e).

One table (`EVENTS`) says which face each event gets and for how long; `on(user_id, event)` is the
one place that decides. At most one face a minute reaches his robot: what comes inside the minute
waits, the strongest kept (`RANK`), and goes when the minute is up. Nothing in his quiet hours, in
Focus, with «تنبيهات ساندي» off, or while he is on a call (there her face follows her words).

Sent as ``<mood>:<ms>`` on the robot's ``mood`` output, only to a board that reports `mood_hold`
(it holds the face that long, then goes back by itself; an older board would refuse it). Never
retained, never a sound or a light. Behind the ``face_events`` switch.
"""
from __future__ import annotations

import contextvars
import logging
import threading
import time
from datetime import datetime, timezone
from typing import Dict, Optional, Tuple

from pymongo.errors import PyMongoError

from app.utils import flags

logger = logging.getLogger(__name__)

SWITCH = "face_events"
CAPABILITY = "mood_hold"
# event → (face, how long it holds, ms). A running job's face lasts past the minute it is resent in.
EVENTS: Dict[str, Tuple[str, int]] = {
    "item_done": ("proud", 4_000),
    "urgent": ("worried", 8_000),
    "result": ("curious", 4_000),
    "job_running": ("thinking", 70_000),
    "job_done": ("big_happy", 4_000),
    "job_failed": ("sad", 4_000),
}
# The strongest first: what wins inside one minute.
RANK = ("worried", "sad", "big_happy", "proud", "curious", "thinking")
WINDOW_S = 60.0

# Per account: when a face last went, and the strongest one waiting for the minute to end.
_last: Dict[str, float] = {}
_waiting: Dict[str, str] = {}
_lock = threading.Lock()


def offered(user_id: str) -> bool:
    return bool(user_id) and flags.on(SWITCH, user_id)


def _stronger(a: str, b: Optional[str]) -> bool:
    return b is None or RANK.index(EVENTS[a][0]) < RANK.index(EVENTS[b][0])


def _quiet(user_id: str) -> bool:
    """Not now: his quiet hours, Focus, «تنبيهات ساندي» off, or a call open."""
    from app.api.voice_ws import calls
    from app.features import focus_store, notify_prefs
    prefs = notify_prefs.get(user_id)
    if not prefs.get("proactive", True) or notify_prefs.quiet(prefs, datetime.now(timezone.utc)):
        return True
    return bool(focus_store.active_focus()) or calls.live(user_id)


def on(user_id: str, event: str) -> bool:
    """``event`` happened for ``user_id`` (in his tenant): his robot's face shows it, now or when
    the minute is up. False when nothing will show."""
    if event not in EVENTS or not offered(user_id):
        return False
    try:
        if _quiet(user_id):
            return False
    except PyMongoError:
        return False
    now = time.monotonic()
    with _lock:
        since = now - _last.get(user_id, -WINDOW_S)
        if since >= WINDOW_S:
            _last[user_id] = now
            go = event
        else:
            if _stronger(event, _waiting.get(user_id)):
                first = user_id not in _waiting
                _waiting[user_id] = event
                if first:
                    ctx = contextvars.copy_context()
                    timer = threading.Timer(WINDOW_S - since, lambda: ctx.run(_flush, user_id))
                    timer.daemon = True
                    timer.start()
            return True
    return _show(user_id, go)


def init_face_events(mongo_db) -> None:
    """An item marked done, from anywhere, shows on his face (`blocks.events.listeners`)."""
    from app.blocks import events
    if _item_done not in events.listeners:
        events.listeners.append(_item_done)


def _item_done(name: str, op: str, row: Dict) -> None:
    from app.blocks import _base
    from app.utils.user_profiles import current_user_id
    if name == _base.ITEMS and op == "done":
        on(str(current_user_id() or ""), "item_done")


def _flush(user_id: str) -> None:
    with _lock:
        event = _waiting.pop(user_id, None)
        if event is None:
            return
        _last[user_id] = time.monotonic()
    try:
        if not _quiet(user_id):
            _show(user_id, event)
    except PyMongoError:
        logger.warning("[face] a waiting face was dropped", exc_info=True)


def _show(user_id: str, event: str) -> bool:
    from app.features import device_store, node_store
    from app.integrations import device_publisher
    mood, ms = EVENTS[event]
    shown = False
    try:
        for d in device_store.devices_on_output("mood"):
            node_id = str((d.get("transport") or {}).get("node_id") or "")
            caps = (node_store.get_node(node_id) or {}).get("capabilities") or []
            topic = device_store.device_topic(d)
            if d.get("online") and topic and CAPABILITY in caps:
                shown = device_publisher.get_device_publisher().send_to_topic(topic, f"{mood}:{ms}") or shown
    except (PyMongoError, OSError, RuntimeError) as exc:  # a face never breaks what caused it
        logger.warning("[face] user=%s event=%s not shown: %s", user_id, event, exc)
        return False
    logger.info("[face] user=%s event=%s mood=%s shown=%s", user_id, event, mood, shown)
    return shown

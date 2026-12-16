"""«Check for updates» from the app: the robot is asked to look for new firmware now.

The robot already checks every six hours and takes the MQTT ``ota`` output as "check now"
(`sandy_mqtt.c::_dispatch`, `ota_check_now`), in safe mode too. It never takes a URL from
the message, so the payload is empty and nothing the caller sends reaches the board: what
the board installs is still only what the update server offers it (`firmware_store`).

Three guarantees:

- Only the caller's own robot is asked. `node_store.get_node` reads the caller's tenant
  only; somebody else's robot is not found, and nothing is published.
- One ask a minute per robot. A check downloads and may restart her, so a held-down button
  must not become a burst of checks. The minute is kept in Mongo, not in a worker's memory,
  because a second press can land on another dyno.
- No claim the board has not earned. An offline robot is said to be offline and nothing is
  sent (the board holds a clean session, so the broker would drop it); a send the broker
  refused gives the minute back, so a retry is not blocked by an ask that never left.

Behind the ``ota_button`` switch (`utils/flags.py`), off until turned on for an account.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.db import get_db
from app.features import trace_store
from app.utils import flags

logger = logging.getLogger(__name__)

FLAG = "ota_button"
COLLECTION = "sandy_ota_asks"
TOPIC = "sandy/node/{node_id}/ota"
# One ask per robot in this many seconds.
ASK_EVERY_S = 60

# Without Mongo (a test, a broken connection) the minute is kept per process, which is
# weaker across dynos but never lets a held-down button through in one.
_memory: Dict[str, float] = {}
_memory_lock = threading.Lock()
_index_ready = False


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _coll():
    """Keyed by node id, which is unique across tenants; ownership is checked before."""
    global _index_ready
    db = get_db()
    if db is None:
        return None
    coll = db[COLLECTION]
    if not _index_ready:
        try:
            coll.create_index("expire_at", expireAfterSeconds=0, background=True)
            _index_ready = True
        except PyMongoError as exc:  # the limit still works without its cleanup
            logger.warning("[ota] expiry index skipped: %s", exc)
    return coll


def _take_slot(node_id: str) -> bool:
    """The robot's minute, taken atomically: True when this press may ask."""
    coll = _coll()
    if coll is not None:
        now = _now()
        fields = {"at": now, "expire_at": now + timedelta(seconds=ASK_EVERY_S)}
        try:
            # A minute that has run out is taken over; a fresh one is not matched.
            hit = coll.update_one(
                {"_id": node_id, "at": {"$lte": now - timedelta(seconds=ASK_EVERY_S)}},
                {"$set": fields})
            if hit.modified_count:
                return True
            coll.insert_one({"_id": node_id, **fields})
            return True
        except DuplicateKeyError:
            return False
        except PyMongoError as exc:
            logger.warning("[ota] Mongo unavailable for the minute, kept in memory: %s", exc)
    with _memory_lock:
        last = _memory.get(node_id)
        now_s = time.monotonic()
        if last is not None and now_s - last < ASK_EVERY_S:
            return False
        _memory[node_id] = now_s
        return True


def _give_back(node_id: str) -> None:
    """The ask never left: the next press may try again at once."""
    with _memory_lock:
        _memory.pop(node_id, None)
    coll = _coll()
    if coll is None:
        return
    try:
        coll.delete_one({"_id": node_id})
    except PyMongoError as exc:
        logger.warning("[ota] the minute for %s was not given back: %s", node_id, exc)


def _ask(node_id: str) -> Dict[str, Any]:
    # Imported here: the device stack pulls in MQTT (C9).
    from app.features.node_store import get_node
    from app.integrations.device_publisher import get_device_publisher

    node: Optional[Dict[str, Any]] = get_node(node_id)
    if node is None:
        logger.warning("[ota] refused: %s is not a robot this caller owns", node_id)
        return {"ok": False, "error": "not_found"}
    # Safe mode still takes `ota`, so only the board being gone counts here.
    if not node.get("last_seen") or not node.get("online"):
        return {"ok": False, "error": "offline",
                "firmware_version": str(node.get("firmware_version") or "")}
    if not _take_slot(node_id):
        return {"ok": False, "error": "already_asked"}
    # Bounded: the publisher waits at most `_CONNECT_WAIT_S` for the broker, then says no.
    if not get_device_publisher().publish_service(TOPIC.format(node_id=node_id), ""):
        _give_back(node_id)
        return {"ok": False, "error": "not_sent"}
    logger.info("[ota] asked %s to check for an update", node_id)
    return {"ok": True, "sent": True,
            "firmware_version": str(node.get("firmware_version") or "")}


def check_now(node_id: str, user_id: str) -> Dict[str, Any]:
    """Ask the caller's robot ``node_id`` to check for an update now. Runs in the caller's
    tenant context. ``error``: ``off`` (switch), ``not_found`` (not his), ``offline``,
    ``already_asked`` (within the minute, nothing sent), ``not_sent`` (broker refused)."""
    node_id = (node_id or "").strip()
    if not flags.on(FLAG, user_id):
        return {"ok": False, "error": "off"}
    if not node_id:
        return {"ok": False, "error": "not_found"}
    started = time.monotonic()
    with trace_store.background(str(user_id or ""), "ota_check", keep=True):
        result = _ask(node_id)
        trace_store.note_tool("ota_check", {"node_id": node_id}, result,
                              ms=(time.monotonic() - started) * 1000)
    return result

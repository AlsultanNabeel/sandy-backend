"""«Check for updates» from the app: the robot is asked to look for new firmware now.

The robot already checks every six hours and takes the ``ota`` command as "check now"
(`sandy_commands.c`, `ota_check_now`), in safe mode too. It never takes a URL from
the message, so the payload is empty and nothing the caller sends reaches the board: what
the board installs is still only what the update server offers it (`firmware_store`).

«Update now» (``force``) sends ``force`` instead: the board skips its weak-signal wait for
that one check (0.13.12, `sandy_ota.c::ota_check_once`); an older board reads it as a plain
check. It has its own minute, so a check that found the signal too weak can be followed at
once by «update now».

An update he asks for goes in now, whatever the hour: `let_through` marks the robot before the
ask leaves, for `LET_THROUGH_S`, and `ota_night`, which otherwise holds updates for the night,
offers it one meanwhile.

Three guarantees:

- Only the caller's own robot is asked. `node_store.get_node` reads the caller's tenant
  only; somebody else's robot is not found, and nothing is sent.
- One ask of each kind (check, update now) a minute per robot. A check downloads and may
  restart her, so a held-down button must not become a burst of checks. The minute is kept
  in Mongo, not in a worker's memory, because a second press can land on another dyno.
- No claim the board has not earned. An offline robot is said to be offline and nothing is
  sent; an ask the robot did not take gives the minute back, so a retry is not blocked.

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
from app.utils.user_profiles import current_user_id

logger = logging.getLogger(__name__)

FLAG = "ota_button"
COLLECTION = "sandy_ota_asks"
ADDRESS = "{node_id}/ota"
# The one value besides an empty one (`sandy_commands.c`).
FORCE = "force"
# On a signal weaker than this (dBm) the board puts the download off (`sandy_ota.c`, `OTA_MIN_RSSI`).
MIN_SIGNAL = -80
# One ask of each kind per robot in this many seconds.
ASK_EVERY_S = 60
# An update he asked for is offered at any hour for this long: its download may fail on a weak
# signal, and the board tries again by itself in minutes, doubling.
LET_THROUGH_S = 3600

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


def _slot(node_id: str, force: bool) -> str:
    return f"{node_id}:force" if force else node_id


def take_slot(node_id: str, every_s: int = ASK_EVERY_S) -> bool:
    """The robot's minute (or ``every_s``), taken atomically: True when this ask may go."""
    coll = _coll()
    if coll is not None:
        now = _now()
        fields = {"at": now, "expire_at": now + timedelta(seconds=every_s)}
        try:
            # A minute that has run out is taken over; a fresh one is not matched.
            hit = coll.update_one(
                {"_id": node_id, "at": {"$lte": now - timedelta(seconds=every_s)}},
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
        if last is not None and now_s - last < every_s:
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


def _let_slot(node_id: str) -> str:
    return f"{node_id}:let"


def let_through(node_id: str) -> None:
    """Its update may go in now, not only at night (`ota_night.may_offer`). Before the ask
    leaves: the board fetches the manifest the moment it takes it."""
    slot = _let_slot(node_id)
    with _memory_lock:
        _memory[slot] = time.monotonic()
    coll = _coll()
    if coll is None:
        return
    now = _now()
    try:
        coll.update_one({"_id": slot}, {"$set": {
            "at": now, "expire_at": now + timedelta(seconds=LET_THROUGH_S)}}, upsert=True)
    except PyMongoError as exc:   # this process still remembers it
        logger.warning("[ota] the let-through for %s is kept in memory: %s", node_id, exc)


def let_through_now(node_id: str) -> bool:
    slot = _let_slot(node_id)
    with _memory_lock:
        last = _memory.get(slot)
    if last is not None and time.monotonic() - last < LET_THROUGH_S:
        return True
    coll = _coll()
    # Its own time and not only the TTL's, which Mongo runs once a minute.
    return coll is not None and coll.find_one(
        {"_id": slot, "expire_at": {"$gt": _now()}}, {"_id": 1}) is not None


def _held_back(node: Dict[str, Any], force: bool) -> str:
    """Why the robot would take the ask and install nothing: it gave this version up after its
    trials (``turned_down``), or its Wi-Fi is too weak and he did not say to go on (``weak_signal``)."""
    from app.features import firmware_store, ota_night
    running = str(node.get("firmware_version") or "")
    waiting = (firmware_store.manifest_for(node["node_id"], running) or {}).get("version")
    if not waiting:
        return ""
    if ota_night.turned_down(current_user_id() or "", node["node_id"], waiting, for_good=True):
        return "turned_down"
    signal = (node.get("telemetry") or {}).get("rssi")
    return "weak_signal" if not force and isinstance(signal, int) and signal < MIN_SIGNAL else ""


def _ask(node_id: str, force: bool) -> Dict[str, Any]:
    # Imported here: the device stack pulls in the robot's link (C9).
    from app.features.node_store import get_node
    from app.integrations.robot_link import get_robot_link

    node: Optional[Dict[str, Any]] = get_node(node_id)
    if node is None:
        logger.warning("[ota] refused: %s is not a robot this caller owns", node_id)
        return {"ok": False, "error": "not_found"}
    # Safe mode still takes `ota`, so only the board being gone counts here.
    if not node.get("last_seen") or not node.get("online"):
        return {"ok": False, "error": "offline",
                "firmware_version": str(node.get("firmware_version") or "")}
    held = _held_back(node, force)
    if held:
        return {"ok": False, "error": held, "firmware_version": str(node.get("firmware_version") or "")}
    slot = _slot(node_id, force)
    if not take_slot(slot):
        return {"ok": False, "error": "already_asked"}
    payload = FORCE if force else ""
    let_through(node_id)
    asked = get_robot_link().send_service(ADDRESS.format(node_id=node_id), payload)
    if not asked:
        _give_back(slot)
        _give_back(_let_slot(node_id))
        return {"ok": False, "error": "offline" if asked.why == "offline" else "not_sent"}
    logger.info("[ota] asked %s to %s", node_id,
                "update now" if force else "check for an update")
    return {"ok": True, "sent": True,
            "firmware_version": str(node.get("firmware_version") or "")}


def check_now(node_id: str, user_id: str, force: bool = False) -> Dict[str, Any]:
    """Ask the caller's robot ``node_id`` to check for an update now, with ``force`` to install
    it even on a weak signal. Runs in the caller's
    tenant context. ``error``: ``off`` (switch), ``not_found`` (not his), ``offline``,
    ``already_asked`` (within the minute, nothing sent), ``turned_down`` or ``weak_signal`` (`_held_back`), ``not_sent`` (the robot never said it took it)."""
    node_id = (node_id or "").strip()
    if not flags.on(FLAG, user_id):
        return {"ok": False, "error": "off"}
    if not node_id:
        return {"ok": False, "error": "not_found"}
    started = time.monotonic()
    with trace_store.background(str(user_id or ""), "ota_check", keep=True):
        result = _ask(node_id, bool(force))
        trace_store.note_tool("ota_check", {"node_id": node_id, "force": bool(force)}, result,
                              ms=(time.monotonic() - started) * 1000)
    return result

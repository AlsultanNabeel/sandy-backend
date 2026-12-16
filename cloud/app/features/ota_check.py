"""«Check for updates» from the app: the robot is asked to look for new firmware now.

The robot already checks every six hours and takes the MQTT ``ota`` output as "check now"
(`sandy_mqtt.c::_dispatch`, `ota_check_now`), in safe mode too. It never takes a URL from
the message, so the payload is empty and nothing the caller sends reaches the board: what
the board installs is still only what the update server offers it (`firmware_store`).

Two guarantees:

- Only the caller's own robot is asked. `node_store.get_node` reads the caller's tenant
  only; somebody else's robot is not found, and nothing is published.
- No claim the board has not earned. An offline robot is said to be offline and nothing is
  sent (the board holds a clean session, so the broker would drop it); a send the broker
  refused is said to be not sent.

Behind the ``ota_button`` switch (`utils/flags.py`), off until turned on for an account.
"""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, Optional

from app.features import trace_store
from app.utils import flags

logger = logging.getLogger(__name__)

FLAG = "ota_button"
TOPIC = "sandy/node/{node_id}/ota"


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
    # Bounded: the publisher waits at most `_CONNECT_WAIT_S` for the broker, then says no.
    if not get_device_publisher().publish_service(TOPIC.format(node_id=node_id), ""):
        return {"ok": False, "error": "not_sent"}
    logger.info("[ota] asked %s to check for an update", node_id)
    return {"ok": True, "sent": True,
            "firmware_version": str(node.get("firmware_version") or "")}


def check_now(node_id: str, user_id: str) -> Dict[str, Any]:
    """Ask the caller's robot ``node_id`` to check for an update now. Runs in the caller's
    tenant context. ``error``: ``off`` (switch), ``not_found`` (not his), ``offline``,
    ``not_sent`` (broker refused)."""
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

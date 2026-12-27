"""Proof of presence: pairing needs someone standing in front of the robot.

The printed box code only starts pairing (a photo of the box was enough to claim
it). The server sends a six-digit code to the robot's face; the account must
type it back. Hashed, bound to node+account, 5 minutes, 5 tries, constant-time compare.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

from app.db import get_db
from app.features import robot_hands
from app.utils.time import as_utc
from app.utils.nlp_normalizer import LATIN_DIGITS

logger = logging.getLogger(__name__)

_COLL = "node_pair_challenges"
TTL_SECONDS = 300
MAX_TRIES = 5
DIGITS = 6


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(node_id: str, tenant: str, code: str) -> str:
    return hashlib.sha256(f"{node_id}|{tenant}|{code}".encode()).hexdigest()


def _show_code(node_id: str, code: str) -> bool:
    from app.integrations.robot_link import get_robot_link

    return bool(get_robot_link().send_service(f"{node_id}/pair_code", code))


@robot_hands.in_turn()
def start(node_id: str, tenant: str) -> Dict[str, Any]:
    """Make and send a code for (node, account), replacing any earlier one; a board that is
    not there (`node_store.unpaired_board_present`) gets none, or the
    app would say «look at her screen» for five minutes."""
    db = get_db()
    if db is None or not node_id or not tenant:
        return {"ok": False, "error": "no_store"}
    from app.features.node_store import unpaired_board_present

    if not unpaired_board_present(node_id):
        return {"ok": False, "error": "not_connected"}
    code = f"{secrets.randbelow(10 ** DIGITS):0{DIGITS}d}"
    db[_COLL].update_one(
        {"node_id": node_id, "tenant": tenant},
        {"$set": {"hash": _hash(node_id, tenant, code), "tries": 0,
                  "expires_at": _now() + timedelta(seconds=TTL_SECONDS),
                  "created_at": _now()}},
        upsert=True,
    )
    sent = _show_code(node_id, code)
    logger.info("[pair_presence] challenge for %s (%s)", node_id,
                "sent" if sent else "not delivered")
    return {"ok": True, "sent": sent, "expires_in": TTL_SECONDS}


def under_way(node_id: str) -> bool:
    """Someone in front of it was shown a code that still stands: it is about to be his."""
    return get_db()[_COLL].find_one({"node_id": node_id, "expires_at": {"$gt": _now()}},
                                    {"_id": 1}) is not None


def over(node_id: str) -> None:
    """It was paired: a code shown to anyone else before is worth nothing now."""
    get_db()[_COLL].delete_many({"node_id": node_id})


def confirm(node_id: str, tenant: str, code: str) -> Dict[str, Any]:
    """True only for the live code this account was sent for this robot."""
    db = get_db()
    if db is None:
        return {"ok": False, "error": "no_store"}
    # Arabic-Indic and Persian digits are the same digits (an Arabic keyboard types them).
    code = "".join(ch for ch in str(code or "").translate(LATIN_DIGITS) if ch in "0123456789")
    doc = db[_COLL].find_one({"node_id": node_id, "tenant": tenant})
    if doc is None:
        return {"ok": False, "error": "presence_missing"}
    if as_utc(doc.get("expires_at")) < _now():
        db[_COLL].delete_one({"_id": doc["_id"]})
        return {"ok": False, "error": "presence_expired"}
    if int(doc.get("tries", 0)) >= MAX_TRIES:
        db[_COLL].delete_one({"_id": doc["_id"]})
        return {"ok": False, "error": "presence_locked"}
    if len(code) != DIGITS or not hmac.compare_digest(
            _hash(node_id, tenant, code), str(doc.get("hash", ""))):
        db[_COLL].update_one({"_id": doc["_id"]}, {"$inc": {"tries": 1}})
        left = MAX_TRIES - int(doc.get("tries", 0)) - 1
        return {"ok": False, "error": "presence_wrong", "tries_left": max(left, 0)}
    db[_COLL].delete_one({"_id": doc["_id"]})
    return {"ok": True}


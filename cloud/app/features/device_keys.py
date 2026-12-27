"""Each board's own voice HMAC key, so one opened robot doesn't unlock the fleet.

After pairing, a shared-key hello is answered with a fresh per-board key
(``issued``); the board's first hello signed with it (``"kv": 2``) marks it
``confirmed`` and the shared key is refused for that board from then on. Keys
are only handed out within ENROL_WINDOW_MIN of pairing, and a paired board is let
in on the shared key only inside that window (``enrolment_open``): one that never
took its key is told ``rekey_needed`` until its owner opens the window again
(``reopen_enrolment``). Stored encrypted when SANDY_LTM_KEY is set; keyed by
device id (read before any tenant exists).

A board is prepared (``scripts/provision_brain.py``) with a first key of its own, kept here
under its id (``factory_key``): until it is paired it signs with that one, and the shared key
never speaks for it. Only a board prepared before that signs its first hellos with the shared key.
"""

from __future__ import annotations

import logging
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

from pymongo.errors import DuplicateKeyError

from app.db import get_db

logger = logging.getLogger(__name__)

_COLL = "sandy_device_keys"
_FACTORY = "sandy_factory_keys"
KEY_VERSION = 2          # the `kv` a hello signed with the board's own key carries
ENROL_WINDOW_MIN = 15    # how long after pairing a board may collect its key
_HEX_KEY = re.compile(r"[0-9a-f]{64}")


class KeyUnreadable(RuntimeError):
    """A key is on record but this server cannot read it (SANDY_LTM_KEY wrong or
    changed). Not the board's fault: callers answer with a temporary error, never
    with "unknown key", which makes the board throw its key away."""


def _coll():
    db = get_db()
    return None if db is None else db[_COLL]


def get_key(device_id: str) -> Optional[Dict[str, Any]]:
    """``{"key": bytes, "state": "issued"|"confirmed"}`` or None when there is none.

    Raises KeyUnreadable when a record exists that cannot be decrypted."""
    coll = _coll()
    device_id = (device_id or "").strip()
    if coll is None or not device_id:
        return None
    doc = coll.find_one({"_id": device_id})
    if not doc or not doc.get("key"):
        return None
    from app.utils.ltm_crypto import decrypt_field

    hex_key = decrypt_field(str(doc["key"]))
    try:
        key = bytes.fromhex(hex_key)
    except ValueError:
        logger.error("[device_keys] stored key for %s is unreadable", device_id)
        raise KeyUnreadable(device_id) from None
    return {"key": key, "hex": hex_key, "state": doc.get("state", "issued")}


def factory_key(device_id: str) -> Optional[bytes]:
    """The key this board was prepared with, as the board signs with it (its hex text), or
    None for one prepared with the shared key. Raises KeyUnreadable."""
    db = get_db()
    device_id = (device_id or "").strip()
    if db is None or not device_id:
        return None
    doc = db[_FACTORY].find_one({"_id": device_id})
    if not doc:
        return None
    from app.utils.ltm_crypto import decrypt_field

    hex_key = decrypt_field(str(doc.get("key") or ""))
    if not _HEX_KEY.fullmatch(hex_key):
        logger.error("[device_keys] stored factory key for %s is unreadable", device_id)
        raise KeyUnreadable(device_id)
    return hex_key.encode()


def register_factory_key(device_id: str, hex_key: str, replace: bool = False) -> Optional[str]:
    """Keep the key a board is being prepared with. None when kept, else why not.

    Never for a board an account holds, so a robot in use cannot be cut off; and over another
    key only with ``replace``. The same key again is fine: a preparation that stopped halfway."""
    db = get_db()
    if db is None:
        return "no_store"
    if not _HEX_KEY.fullmatch(hex_key):
        return "bad_key"
    if db["sandy_nodes"].find_one({"node_id": device_id}, {"_id": 1}) is not None:
        return "paired"
    from app.utils.ltm_crypto import encrypt_field

    row = {"key": encrypt_field(hex_key), "at": datetime.now(timezone.utc)}
    try:
        db[_FACTORY].insert_one({"_id": device_id, **row})
    except DuplicateKeyError:
        if not replace and factory_key(device_id) != hex_key.encode():
            return "exists"
        db[_FACTORY].update_one({"_id": device_id}, {"$set": row})
    logger.info("[device_keys] %s was prepared with a key of its own", device_id)
    return None


def issue_key(device_id: str) -> Optional[str]:
    """The board's pending key as hex (re-sent, not replaced, if already issued)."""
    coll = _coll()
    device_id = (device_id or "").strip()
    if coll is None or not device_id:
        return None
    current = get_key(device_id)
    if current and current["state"] != "issued":
        return None
    if coll.find_one({"_id": device_id,
                      "enrol_until": {"$gt": datetime.now(timezone.utc)}}) is None:
        return None
    if current:
        return current["hex"]
    from app.utils.ltm_crypto import encrypt_field

    hex_key = secrets.token_hex(32)
    # Only fills a keyless record, so a concurrent issue keeps its key.
    coll.update_one(
        {"_id": device_id, "key": {"$exists": False}},
        {"$set": {"key": encrypt_field(hex_key), "state": "issued",
                  "issued_at": datetime.now(timezone.utc)}},
    )
    stored = get_key(device_id)
    return stored["hex"] if stored and stored["state"] == "issued" else None


def open_enrolment(device_id: str, minutes: int = ENROL_WINDOW_MIN) -> None:
    """Owner just paired: open the key window (never for an already-confirmed key)."""
    coll = _coll()
    device_id = (device_id or "").strip()
    if coll is None or not device_id:
        return
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    coll.update_one({"_id": device_id, "state": {"$ne": "confirmed"}},
                    {"$set": {"enrol_until": until}}, upsert=False)
    if coll.find_one({"_id": device_id}) is None:
        try:
            coll.insert_one({"_id": device_id, "enrol_until": until})
        except DuplicateKeyError:
            pass        # asked twice at once: the other one opened it


def enrolment_open(device_id: str) -> bool:
    """True while the board's pairing window is open (the only time the shared key is
    enough for a paired board)."""
    coll = _coll()
    device_id = (device_id or "").strip()
    if coll is None or not device_id:
        return False
    return coll.find_one({"_id": device_id,
                          "enrol_until": {"$gt": datetime.now(timezone.utc)}}) is not None


def reopen_enrolment(user_id: str, node_id: str, minutes: int = ENROL_WINDOW_MIN) -> bool:
    """The owner re-keys his board: whatever key it held is dropped and a fresh window
    opens, so its next shared-key hello collects a new key. Only for a board the
    caller's account has paired; False otherwise (or with no database).

    A board that still has its confirmed key is answered ``key_unknown`` on its next
    hello, drops it and enrols again inside this window."""
    db = get_db()
    user_id = (user_id or "").strip()
    node_id = (node_id or "").strip()
    if db is None or not user_id or not node_id:
        return False
    from app.features import robot_hands
    with robot_hands.turn(node_id):   # his for the whole of it, never one sold meanwhile
        if db["sandy_nodes"].find_one({"node_id": node_id, "user_id": user_id}) is None:
            return False
        revoke_key(node_id)
        open_enrolment(node_id, minutes)
    logger.info("[device_keys] %s re-key window opened by its owner", node_id)
    return True


def confirm_key(device_id: str) -> None:
    """The board signed with its own key: the shared key is refused from now."""
    coll = _coll()
    if coll is None:
        return
    coll.update_one(
        {"_id": (device_id or "").strip(), "state": "issued"},
        {"$set": {"state": "confirmed", "confirmed_at": datetime.now(timezone.utc)}},
    )
    logger.info("[device_keys] %s now authenticates with its own key", device_id)


def revoke_key(device_id: str) -> None:
    """Forget the board's key (un-pairing). It re-enrols after its next pairing."""
    coll = _coll()
    if coll is None:
        return
    coll.delete_one({"_id": (device_id or "").strip()})

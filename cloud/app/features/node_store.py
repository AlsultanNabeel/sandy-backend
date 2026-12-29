"""Node registry (sandy_nodes): paired Sandy boards, bound to a tenant by the code on the box.

Stores node_id, label, code_hash (never the raw code), capabilities, outputs,
firmware_version, online/last_seen, telemetry, paired_at. Pure data: heartbeats
arrive on the robot's control link (api/control_ws.py) → ingest_status().
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.utils.tenant_db import scoped
from app.db import configure, get_db
from app.features import robot_hands
from app.utils.nlp_normalizer import LATIN_DIGITS

from pymongo.errors import DuplicateKeyError, PyMongoError

logger = logging.getLogger(__name__)

_COLL = "sandy_nodes"

# سقف أمان، مش حد منتج.
MAX_NODES = 100

# The kinds of output a board may have; and what it can do besides, said as its link opens:
# `screen_card` draws a card on its face (`features/face_cards`), `mood_hold` holds a face for
# a time and goes back by itself (`features/face_events`), `radio` plays a station from its own
# radio socket (`features/radio_store`), `screen_note` draws a reminder under her small face
# (`services/schedule_runner`), `screen_busy` a line of what she is busy with (`features/robot_busy`),
# `idle_life` a small move between tasks (`features/idle_life`), `events` what happens on it,
# sent as it happens (`features/robot_events`).
OUTPUT_KINDS = frozenset({"relay", "pwm", "servo", "buzzer", "ir", "audio"})
KNOWN_CAPABILITIES = OUTPUT_KINDS | {"screen_card", "screen_note", "mood_hold", "radio", "screen_busy",
                                     "idle_life", "events", "idle_scenes", "idle_fill"}

# A board nobody paired is heard here, keyed by its id (its heartbeat is otherwise dropped),
# so pairing can say «not connected» instead of sending its face a code it will never show.
_SIGHTINGS = "node_sightings"
# Its heartbeat comes every fifteen seconds: three missed is gone.
PRESENT_WITHIN = timedelta(seconds=45)

# A release's erase, kept until the board shows it was wiped: a board off at release would
# otherwise keep the seller's Wi-Fi for ever while the app said done.
_PENDING_ERASE = "node_pending_erase"
# Sent again on its heartbeats, at most this often.
ERASE_RESEND = timedelta(minutes=1)
# Long enough for a robot in a box between owners; past it the row goes by itself.
ERASE_KEPT_DAYS = 30


def init_node_store(mongo_db) -> None:
    _provisioned.clear()
    configure(mongo_db)
    if mongo_db is None:
        return
    # One try each: a failed one must not skip the rest, least of all the uniqueness ones.
    jobs = [
        ("user_id+node_id", lambda: mongo_db[_COLL].create_index(
            [("user_id", 1), ("node_id", 1)], unique=True, background=True)),
        # Heartbeat ingest looks nodes up by code hash across tenants.
        ("code_hash", lambda: mongo_db[_COLL].create_index(
            [("code_hash", 1)], background=True)),
        # One owner per board, enforced by the database (the read-then-insert check races).
        ("node_id_owner_unique", lambda: mongo_db[_COLL].create_index(
            [("node_id", 1)], unique=True, background=True, name="node_id_owner_unique")),
        # One robot per account (the owner's decision). Not built over an account that has
        # two already: that is logged here and left to the owner, never unpaired by itself.
        ("one_robot_per_account", lambda: mongo_db[_COLL].create_index(
            [("user_id", 1)], unique=True, background=True, name="one_robot_per_account")),
        # The monitor's sweep for robots not heard lately (`monitor.robots_gone`).
        ("last_seen", lambda: mongo_db[_COLL].create_index([("last_seen", 1)], background=True)),
        # The minute's idle moves go to the boards that are online (`idle_life.tick`).
        ("online", lambda: mongo_db[_COLL].create_index([("online", 1)], background=True)),
        # A sighting is only for pairing now: a day old is long gone.
        ("node_sightings.last_seen_ttl", lambda: mongo_db[_SIGHTINGS].create_index(
            "last_seen", expireAfterSeconds=24 * 3600, background=True)),
        ("node_pending_erase.since_ttl", lambda: mongo_db[_PENDING_ERASE].create_index(
            "since", expireAfterSeconds=ERASE_KEPT_DAYS * 24 * 3600, background=True)),
    ]
    for label, job in jobs:
        try:
            job()
        except PyMongoError as e:
            logger.warning("[NodeStore] index %s skipped: %s", label, e)
    logger.info("[NodeStore] ready")


def _coll():
    return scoped(get_db(), _COLL)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: Any) -> str:
    return dt.isoformat() if isinstance(dt, datetime) else ""


def _hash_code(code: str) -> str:
    return hashlib.sha256((code or "").strip().lower().encode("utf-8")).hexdigest()


def code_to_node_id(code: str) -> str:
    """node_id from the printed pairing code (lowercase alphanumerics); the firmware applies the same transform."""
    return re.sub(r"[^a-z0-9]", "", (code or "").translate(LATIN_DIGITS).strip().lower())


def _already_ours(coll, code: str) -> Optional[Dict[str, Any]]:
    """The caller's own row for this code, however it is typed this time (the row's hash is of
    the spelling it was first paired with)."""
    return coll.find_one({"$or": [{"code_hash": _hash_code(code)},
                                  {"node_id": code_to_node_id(code)}]})


def _heard_lately(seen: Any) -> bool:
    if not isinstance(seen, datetime):
        return False
    seen = seen if seen.tzinfo else seen.replace(tzinfo=timezone.utc)
    return _now() - seen <= PRESENT_WITHIN


def _is_online(node: Dict[str, Any]) -> bool:
    """Its control link is open and it was heard within `PRESENT_WITHIN`: a link the server
    never saw close (a crash) stops counting by itself."""
    return bool(node.get("online")) and _heard_lately(node.get("last_seen"))


def _public(d: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "node_id": d.get("node_id", ""),
        "label": d.get("label", ""),
        "capabilities": d.get("capabilities", []),
        # A retired board's outputs and fields stay on the row until its next link opens.
        "outputs": [o for o in d.get("outputs") or []
                    if isinstance(o, dict) and not retired_output(o.get("id"))],
        "firmware_version": d.get("firmware_version", ""),
        "online": _is_online(d),
        "last_seen": _iso(d.get("last_seen")),
        "paired_at": _iso(d.get("paired_at")),
        "telemetry": {k: v for k, v in (d.get("telemetry") or {}).items()
                      if k in _TELEMETRY_KEYS},
    }


# Allowlist: what a board says of itself is data, kept only in the shapes below.
_TELEMETRY_KEYS = {
    "mic_l": int, "mic_r": int,
    "mic_l_gain": int, "mic_r_gain": int,
    "mic_l_muted": bool, "mic_r_muted": bool,
    "volume": int, "near_on": bool, "new_look_on": bool,
    "uptime": int, "heap": int, "mood": int,
    "ip": str, "board": str,
    "ssid": str,
    # dBm; below about -75 the link can't carry live voice.
    "rssi": int,
    # The brain's health: last reset reason, restarts ever, least internal RAM it had,
    # its largest block now, safe mode, each part not OK, each task's least stack headroom.
    "boot": int, "boots": int, "heap_min": int, "heap_big": int, "safe": bool,
    # Brownouts since the first boot, and whether enough came in a row that she says her
    # power is weak (also `faults.power`); neither counts toward safe mode.
    "brownouts": int, "power_weak": bool,
    # The settings store: erased at this boot to recover (Wi-Fi and keys lost), and how full.
    "nvs_wiped": bool, "nvs_used": int, "nvs_total": int,
    "faults": dict, "stacks": dict,
}

# A dict member: a few short names to a short string or a number.
_DICT_MAX_ITEMS = 24


def _clean_telemetry(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        return {}
    out: Dict[str, Any] = {}
    for key, kind in _TELEMETRY_KEYS.items():
        if key not in data:
            continue
        try:
            if kind is dict:
                if isinstance(data[key], dict):
                    out[key] = {
                        str(k)[:16]: (v if isinstance(v, int) and not isinstance(v, bool)
                                      else str(v)[:32])
                        for k, v in list(data[key].items())[:_DICT_MAX_ITEMS]
                    }
            elif kind is bool:
                out[key] = bool(data[key])
            elif kind is str:
                # Capped: untrusted input.
                out[key] = str(data[key])[:32]
            else:
                out[key] = int(data[key])
        except (TypeError, ValueError):
            continue
    return out


def _clean_caps(caps: Any) -> List[str]:
    if not isinstance(caps, list):
        return []
    return [c for c in (str(x).strip().lower() for x in caps) if c in KNOWN_CAPABILITIES]


def _clean_outputs(outputs: Any) -> List[Dict[str, Any]]:
    """Keep only well-formed {id, kind} outputs with a known kind (untrusted heartbeat input)."""
    if not isinstance(outputs, list):
        return []
    clean: List[Dict[str, Any]] = []
    for o in outputs[:32]:
        if not isinstance(o, dict):
            continue
        oid = str(o.get("id", "")).strip()[:32]
        kind = str(o.get("kind", "")).strip().lower()
        if oid and kind in OUTPUT_KINDS and not retired_output(oid):
            clean.append({"id": oid, "kind": kind})
    return clean


# ── Pairing ─────────────────────────────────────────────────────────────────

def _provision(node_id: str, outputs: Any, label: str = "") -> None:
    """Create devices for declared outputs in the current tenant; never fails a pairing."""
    if not isinstance(outputs, list) or not outputs:
        return
    try:
        from app.features.node_provision import provision_from_outputs
        provision_from_outputs(node_id, outputs, label)
    except Exception as e:  # noqa: BLE001
        logger.warning("[NodeStore] provisioning %s failed: %s", node_id, e)


def _is_legacy_owner(user_id: Any) -> bool:
    """هل هالحساب هو حساب «المالك» القديم (ما عاد فيه دخول)؟ سؤال أمني: أي توسيع بيسمح بأخذ روبوت حدا تاني."""
    if not user_id:
        return False
    try:
        from app.features import users_store
        owner = users_store.get_user(str(user_id)) or {}
        return str(owner.get("provider") or "") == "owner"
    except Exception:  # noqa: BLE001 — الافتراض الآمن الرفض
        return False


def _has_another_robot(coll, node_id: str) -> bool:
    """One robot per account: the caller already paired a board other than this one."""
    return coll.find_one({"node_id": {"$ne": node_id}}, {"_id": 1}) is not None


def pair_precheck(code: str) -> Dict[str, Any]:
    """Pairing state before writing: ``ours``, ``claimed`` by another account,
    ``one_robot`` (this account has another), or ``free``."""
    code = (code or "").strip()
    node_id = code_to_node_id(code)
    if len(code) < 4 or not node_id:
        return {"state": "bad_code"}
    coll = _coll()
    if coll is None:
        return {"state": "no_store"}
    if _already_ours(coll, code) is not None:
        return {"state": "ours", "node_id": node_id}
    if get_db() is not None:
        claimed = get_db()[_COLL].find_one({"node_id": node_id})
        if claimed is not None and not _is_legacy_owner(claimed.get("user_id")):
            return {"state": "claimed", "node_id": node_id}
    if _has_another_robot(coll, node_id):
        return {"state": "one_robot", "node_id": node_id}
    return {"state": "free", "node_id": node_id}


@robot_hands.in_turn(code_to_node_id)
def pair_node(code: str, label: str = "") -> Dict[str, Any]:
    """Bind a factory pairing code to the current tenant (idempotent for the same tenant)."""
    coll = _coll()
    if coll is None:
        return {"ok": False, "error": "no_store"}
    code = (code or "").strip()
    if len(code) < 4:
        return {"ok": False, "error": "bad_code"}
    existing = _already_ours(coll, code)
    if existing is not None:
        # Already ours; still provision (it may have paired before any heartbeat).
        _provision(existing["node_id"], existing.get("outputs"),
                   existing.get("label", ""))
        _open_key_enrolment(existing["node_id"])
        return {"ok": True, "node_id": existing["node_id"], "already": True}

    node_id = code_to_node_id(code)
    if not node_id:
        return {"ok": False, "error": "bad_code"}
    if _has_another_robot(coll, node_id):
        return {"ok": False, "error": "one_robot"}
    # Paired again, by anyone: an erase still waiting from its last release must never
    # reach it. Dropped before the claim, so an erase on its way finds nothing.
    if get_db() is not None:
        get_db()[_PENDING_ERASE].delete_one({"_id": node_id})

    # مطالَبة مرّة وحدة عبر كل الحسابات: أول حساب بيربط بيملك.
    if get_db() is not None:
        # لو فشلت القراءة ما بنكمل: «ما قدرت أتأكد» لازم يوقف المطالبة.
        claimed = get_db()[_COLL].find_one({"node_id": node_id})
        if claimed is not None and not _is_legacy_owner(claimed.get("user_id")):
            logger.warning("[NodeStore] %s already claimed — refusing", node_id)
            return {"ok": False, "error": "already_claimed"}
        if claimed is not None:
            # استثناء ضيّق: الحساب «المالك» القديم ما فيه دخول، فبدونه صاحب الروبوت بينقفل برّاه.
            logger.info("[NodeStore] %s was held by the pre-accounts owner — "
                        "handing it to its new account", node_id)
            get_db()[_COLL].delete_one({"_id": claimed["_id"]})

    try:
        coll.insert_one({
            "node_id": node_id,
            "label": (label or "Sandy node").strip(),
            "code_hash": _hash_code(code),
            "capabilities": [],
            "outputs": [],
            "firmware_version": "",
            "online": False,
            "paired_at": _now(),
        })
    except DuplicateKeyError:
        # Either index: this board went to another account, or this account paired
        # another board at the same moment (`one_robot_per_account`).
        if _has_another_robot(coll, node_id):
            return {"ok": False, "error": "one_robot"}
        logger.warning("[NodeStore] %s claimed concurrently — refusing", node_id)
        return {"ok": False, "error": "already_claimed"}
    # A key left from whoever had it before is not this owner's.
    from app.features.device_keys import revoke_key
    try:
        revoke_key(node_id)
    except PyMongoError as exc:
        coll.delete_one({"node_id": node_id})
        logger.warning("[NodeStore] could not revoke the old key of %s: %s", node_id, exc)
        return {"ok": False, "error": "pair_failed"}
    _open_key_enrolment(node_id)
    from app.features import pair_presence
    pair_presence.over(node_id)
    robot_hands.changed(node_id)   # his now: its next link takes everything, and hands it its own key
    return {"ok": True, "node_id": node_id, "already": False}


def _open_key_enrolment(node_id: str) -> None:
    """Pairing is when the owner vouches for the board: open its voice-key enrolment."""
    try:
        from app.features.device_keys import open_enrolment
        open_enrolment(node_id)
    except Exception as exc:  # noqa: BLE001
        logger.warning("[NodeStore] key enrolment not opened for %s: %s", node_id, exc)


def list_nodes() -> List[Dict[str, Any]]:
    coll = _coll()
    if coll is None:
        return []
    return [_public(d) for d in coll.find({}).sort("paired_at", 1).limit(MAX_NODES)]


def get_node(node_id: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None:
        return None
    node = coll.find_one({"node_id": (node_id or "").strip()})
    if not node:
        return None
    node["online"] = _is_online(node)
    return node


def rename_node(node_id: str, label: str) -> Dict[str, Any]:
    coll = _coll()
    if coll is None:
        return {"ok": False, "error": "no_store"}
    label = (label or "").strip()
    if not label:
        return {"ok": False, "error": "bad_label"}
    r = coll.update_one({"node_id": (node_id or "").strip()},
                        {"$set": {"label": label}})
    if r.matched_count == 0:
        return {"ok": False, "error": "not_found"}
    return {"ok": True, "node_id": node_id}


def _erase_command(node_id: str, key: Optional[bytes] = None,
                   signer: Optional[str] = None) -> Optional[str]:
    """``erase:<ms>:<hmac>``, signed like the voice hello: with ``key``, else the board's
    own key, or its first one while it has none (`_first_key`). The board refuses anything unsigned or
    more than five minutes old.

    ``signer`` is the key id named in the signed text and whose key signs it."""
    import hashlib
    import hmac
    import time

    from app.features.device_keys import get_key

    signer = signer or node_id
    if key is None:
        record = get_key(signer)
        key = record["key"] if record else _first_key(signer)
    if not key:
        return None
    ms = str(int(time.time() * 1000))
    mac = hmac.new(key, f"factory_reset|{signer}|{ms}".encode(), hashlib.sha256).hexdigest()
    return f"erase:{ms}:{mac}"


def _first_key(node_id: str) -> bytes:
    """What a board signs and checks with before it has a key from pairing: the one it was
    prepared with, or the shared one. Raises ``KeyUnreadable``."""
    from app.api.voice_ws._config import _HMAC_KEY
    from app.features.device_keys import factory_key

    return factory_key(node_id) or _HMAC_KEY


def signing_keys(signer: str) -> List[bytes]:
    """The keys a board may check a signed command with: its own, and its first one while
    it has none. A key only issued, not confirmed, may never have been saved on the board,
    which then still checks with the first: both. Raises ``KeyUnreadable``."""
    from app.features.device_keys import get_key

    record = get_key(signer)
    keys = [record["key"]] if record else []
    if not record or record.get("state") != "confirmed":
        keys.append(_first_key(signer))
    return [k for k in keys if k]


def _erase_commands(node_id: str, signer: Optional[str] = None) -> List[str]:
    """The erase as the board will check it, once per key it may check it with."""
    keys = signing_keys(signer or node_id)
    return [c for c in (_erase_command(node_id, k, signer) for k in keys) if c]


def _wipe_board(node_id: str) -> bool:
    """Tell the board to forget its network credentials. Best effort."""
    try:
        from app.integrations.robot_link import get_robot_link

        commands = _erase_commands(node_id)
        if not commands:
            logger.warning("[NodeStore] no key to sign the factory reset of %s", node_id)
            return False
        # Signed with each key it may check with, until it takes one.
        return any(get_robot_link().send_service(f"{node_id}/factory_reset", c)
                   for c in commands)
    except Exception as exc:  # noqa: BLE001 — an offline board must not block the release
        logger.warning("[NodeStore] factory reset not delivered to %s: %s",
                       node_id, exc)
        return False


@robot_hands.in_turn()
def unpair_node(node_id: str) -> Dict[str, Any]:
    """Release a node and every device that actuates through it.

    Its devices are deleted, not flagged. Returns the device count and whether the board was wiped.
    """
    coll = _coll()
    if coll is None:
        return {"ok": False, "error": "no_store"}
    node_id = (node_id or "").strip()
    node = coll.find_one({"node_id": node_id})
    if not node:
        return {"ok": False, "error": "not_found"}

    # Wipe the board first, while the caller still owns it (account deletion also
    # comes through here). An offline board doesn't block the release. «Wiped» only when
    # the board said it took it.
    board_wiped = _wipe_board(node_id)
    # Taken is not yet done: keep it until the board shows it was wiped.
    _keep_erase(node_id, taken=board_wiped)

    from app.features.device_keys import revoke_key
    from app.features.device_store import delete_devices_for_node

    # Devices before the node row: when they stay, so does it, and asking again finishes it.
    devices_removed = delete_devices_for_node(node_id)
    if devices_removed is None:
        # Its devices would outlive it, with nothing left to refuse them: stop here.
        return {"ok": False, "error": "release_failed", "board_wiped": board_wiped}
    # A sold robot must enrol a fresh voice key: with the old one still on record the next
    # owner's could not. Not revoked, the release stops here and asking again finishes it.
    try:
        revoke_key(node_id)
    except PyMongoError as exc:
        logger.warning("[NodeStore] could not revoke the voice key of %s: %s", node_id, exc)
        return {"ok": False, "error": "release_failed", "board_wiped": board_wiped}
    r = coll.delete_one({"node_id": node_id})
    if r.deleted_count == 0:
        return {"ok": False, "error": "not_found",
                "devices_removed": devices_removed, "board_wiped": board_wiped}
    # A heartbeat read before the row went may have made its parts again.
    delete_devices_for_node(node_id)
    robot_hands.changed(node_id)   # nobody's now: only the pairing code and its erase reach it
    return {"ok": True, "node_id": node_id,
            "devices_removed": devices_removed, "board_wiped": board_wiped,
            "erase_pending": True}


def _keep_erase(node_id: str, taken: bool) -> None:
    """The release's erase, kept for the board's next heartbeats (`_erase_if_pending`):
    its own key, sealed (it is revoked next and the board still checks with it), and the
    restart count and network it had, which is how its wipe shows (both reset or change).
    ``taken``: the board said it took the erase."""
    from app.features.device_keys import KeyUnreadable, get_key
    from app.utils.ltm_crypto import encrypt_field

    db = get_db()
    if db is None:
        return
    try:
        record = get_key(node_id)
        node = db[_COLL].find_one({"node_id": node_id}) or {}
        tel = node.get("telemetry") or {}
        db[_PENDING_ERASE].update_one({"_id": node_id}, {"$set": {
            "key": encrypt_field(record["hex"]) if record else None,
            "boots": tel.get("boots") if isinstance(tel.get("boots"), int) else None,
            "ssid": str(tel.get("ssid") or "") or None,
            "taken": taken, "since": _now(), "sent_at": None,
        }}, upsert=True)
    except (PyMongoError, KeyUnreadable) as exc:  # the release itself must still go through
        logger.warning("[NodeStore] erase of %s not kept for later: %s", node_id, exc)


def _erase_if_pending(node_id: str, telemetry: Dict[str, Any]) -> None:
    """A released board's heartbeat: send its erase again, unless it shows it was wiped
    (its restart count fell below the one at release, or it took the erase and that count did
    not grow, or is on another network), or it belongs to an account again, which it is never sent to. Another network
    alone is no sign: a board that was off at the release may know several of his."""
    db = get_db()
    pending = db[_PENDING_ERASE].find_one({"_id": node_id})
    if pending is None:
        return
    tel = telemetry if isinstance(telemetry, dict) else {}
    boots, ssid = tel.get("boots"), str(tel.get("ssid") or "")
    wiped = (isinstance(boots, int) and isinstance(pending.get("boots"), int)
             and boots < pending["boots"] + bool(pending.get("taken")))
    moved = bool(pending.get("taken") and ssid and pending.get("ssid") and ssid != pending["ssid"])
    if wiped or moved:
        db[_PENDING_ERASE].delete_one({"_id": node_id})
        logger.info("[NodeStore] %s shows it was wiped (%s); erase dropped", node_id,
                    "restart count reset" if wiped else "another network")
        return
    if _resend_erase(node_id):
        logger.info("[NodeStore] erase sent again to released board %s", node_id)


@robot_hands.in_turn()
def _resend_erase(node_id: str) -> bool:
    """One pending erase sent again: claimed at most once a minute across workers, never to
    a robot paired again since (the row goes) or being paired now (it waits), signed with the kept own key and its first
    one, since the board checks with whichever it still has."""
    from app.features import pair_presence
    from app.integrations.robot_link import get_robot_link
    from app.utils.ltm_crypto import decrypt_field

    if pair_presence.under_way(node_id):
        return False
    db = get_db()
    now = _now()
    claimed = db[_PENDING_ERASE].find_one_and_update(
        {"_id": node_id,
         "$or": [{"sent_at": None}, {"sent_at": {"$lt": now - ERASE_RESEND}}]},
        {"$set": {"sent_at": now}})
    if claimed is None:
        return False
    if owner_of(node_id):
        # Paired again while this ran: never wipe someone's robot.
        db[_PENDING_ERASE].delete_one({"_id": node_id})
        return False
    own = bytes.fromhex(decrypt_field(claimed["key"])) if claimed.get("key") else None
    commands = [_erase_command(node_id, key) for key in (own, _first_key(node_id)) if key]
    taken = any(get_robot_link().send_service(f"{node_id}/factory_reset", c)
                for c in commands if c)
    if taken:
        db[_PENDING_ERASE].update_one({"_id": node_id}, {"$set": {"taken": True}})
    return taken


# ── Heartbeat ingest (firmware-facing, runs outside a tenant) ────────────────

def retired_output(output_id: Any) -> bool:
    """An output under a branch (``cam/flash``, ``room/light``): one of the boards that
    shared the robot's id before the robot was its only board. Its rows stay in the
    database and are passed over everywhere: never listed, never sent to."""
    return "/" in str(output_id or "")


def part_present(node: Optional[Dict[str, Any]], output: Any) -> Optional[bool]:
    """Whether the board that serves ``output`` is there now.

    False when its link is closed or runs in safe mode, which takes none of its outputs,
    and for a retired output; None when the board was never heard from. ``node`` as
    `list_nodes` or `get_node` give it.
    """
    if not node:
        return None
    if retired_output(output):
        return False
    if not node.get("last_seen"):
        return None
    return bool(node.get("online")) and not (node.get("telemetry") or {}).get("safe")


def _merge_outputs(node_id: str, incoming: List[Dict[str, Any]],
                   current: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """The heartbeat's outputs are the whole board; declaring nothing keeps what it had
    (silence is not a claim that the hardware is gone). A retired board's outputs go.

    ``current`` is the node document when the caller already read it.
    """
    fresh = _clean_outputs(incoming)
    if fresh:
        return fresh
    if current is None:
        current = get_node_any_tenant(node_id) or {}
    return [o for o in current.get("outputs") or []
            if isinstance(o, dict) and not retired_output(o.get("id"))]


def _merge_telemetry(current: Dict[str, Any], incoming: Dict[str, Any]) -> Dict[str, Any]:
    """Update only the keys this heartbeat carries. A key no longer known (a retired board's
    `cam_*` and `room_*`) is dropped."""
    fresh = _clean_telemetry(incoming)
    existing = current.get("telemetry") or {}
    if not isinstance(existing, dict):
        existing = {}
    return {**{k: v for k, v in existing.items() if k in _TELEMETRY_KEYS}, **fresh}


def get_node_any_tenant(node_id: str, strict: bool = False) -> Optional[Dict[str, Any]]:
    """One node by id across tenants — ingest path only, never a request handler. ``strict``
    raises when it cannot be read, for who must not take that for a board nobody paired."""
    if get_db() is None:
        return None
    try:
        return get_db()[_COLL].find_one({"node_id": (node_id or "").strip()})
    except Exception:  # noqa: BLE001
        if strict:
            raise
        return None


def owner_of(node_id: str) -> str:
    """The account a board is paired to, "" for none. Raises when it cannot be read."""
    row = get_db()[_COLL].find_one({"node_id": (node_id or "").strip()}, {"user_id": 1})
    return str((row or {}).get("user_id") or "")


# The parts of a board are gone over again this often while nothing about them changes: on every
# beat it was three reads each fifteen seconds, all day, for nothing.
PROVISION_EVERY_S = 300
_provisioned: Dict[str, Tuple[str, float]] = {}   # node: (its owner, version and parts, when)


def look_again(node_id: str) -> None:
    """A device of the board is gone: its parts are gone over on the next beat."""
    _provisioned.pop(node_id, None)


def _provision_due(node_id: str, whose: str, parts: List[Dict[str, Any]], came_up: bool) -> bool:
    what = f"{whose}:{parts!r}"
    done = _provisioned.get(node_id)
    if not came_up and done and done[0] == what and time.monotonic() - done[1] < PROVISION_EVERY_S:
        return False
    _provisioned[node_id] = (what, time.monotonic())
    return True


def ingest_status(node_id: str, online: bool = True,
                  capabilities: Optional[List[str]] = None,
                  outputs: Optional[List[Dict[str, Any]]] = None,
                  firmware_version: str = "",
                  telemetry: Optional[Dict[str, Any]] = None,
                  owner: Optional[str] = None,
                  came_up: bool = False) -> Dict[str, Any]:
    """What a board's control link says, by node_id, cross-tenant; best-effort, never raises.

    ``online`` is the link: open, or just closed. ``owner``: whose the board was as its
    link opened ("" nobody's); once it is another's it counts for nothing, and the board
    opens a new one. ``came_up``: the board has just opened this link, and its face is shown
    what is true now.
    """
    if get_db() is None:
        return {"ok": False, "error": "no_store"}
    try:
        node_id = (node_id or "").strip()
        # Read once; both merges and provisioning use it.
        current = get_node_any_tenant(node_id)
        if current is None:
            # Not paired yet: only that it is there, for pairing, and an erase it still owes.
            tel = telemetry if isinstance(telemetry, dict) else {}
            seen = {"online": bool(online), "last_seen": _now()}
            if "safe" in tel:
                seen["safe"] = bool(tel["safe"])
            get_db()[_SIGHTINGS].update_one({"_id": node_id}, {"$set": seen}, upsert=True)
            # Not before it has said what it is: that is how a wipe shows.
            if online and tel:
                _erase_if_pending(node_id, tel)
            return {"ok": False}
        if owner is not None and owner != str(current.get("user_id") or ""):
            return {"ok": False, "error": "limited"}
        update: Dict[str, Any] = {"online": bool(online)}
        if online:
            update["last_seen"] = _now()
        if capabilities is not None:
            update["capabilities"] = _clean_caps(capabilities)
        if isinstance(outputs, list):
            update["outputs"] = _merge_outputs(node_id, outputs, current)
        if firmware_version:
            from app.features import robot_news   # it reads this store's rows (C9)
            update["firmware_version"] = str(firmware_version)[:32]
            update.update(robot_news.noted(str(current.get("firmware_version") or ""),
                                           update["firmware_version"]))
        if telemetry is not None:
            update["telemetry"] = _merge_telemetry(current, telemetry)
        r = get_db()[_COLL].update_one(
            {"node_id": node_id, "user_id": current.get("user_id")}, {"$set": update})
        if r.matched_count == 0:
            return {"ok": False}   # unpaired between the read and the write
        # It went, it came back, it restarted: kept thirty days (`robot_events`).
        from app.features import robot_events
        robot_events.from_heartbeat(node_id, current, bool(online), telemetry,
                                    update.get("capabilities"))

        # Outputs become devices, so a firmware upgrade shows up without re-pairing. From the
        # row on the later beats too, every few minutes: the board says its parts once per link,
        # and one he deleted comes back.
        parts = update.get("outputs") or current.get("outputs")
        if online and parts and current.get("user_id") and _provision_due(
                node_id, f"{current['user_id']}:{firmware_version or current.get('firmware_version')}",
                parts, came_up):
            from app.features.node_provision import provision_for_owner
            provision_for_owner(node_id, str(current["user_id"]), parts,
                                str(current.get("label", "")))
        # What the board says its volume and mics are, so «a little lower» starts from there.
        if telemetry and current.get("user_id"):
            from app.features.node_provision import states_for_owner
            states_for_owner(node_id, str(current["user_id"]), telemetry)
        # A board that has just come up shows his focus session and what she is busy with,
        # as they stand (or none).
        if came_up and online and current.get("user_id"):
            from app.features import focus_store, robot_busy
            focus_store.show_on_board(node_id, str(current["user_id"]))
            robot_busy.show_on_board(node_id, str(current["user_id"]))
        return {"ok": True}
    except Exception as e:  # noqa: BLE001
        logger.debug("[NodeStore] ingest_status failed: %s", e)
        return {"ok": False, "error": "exception"}


def unpaired_board_present(node_id: str) -> bool:
    """A board nobody paired is there and can show a pairing code: its link is open, it was
    heard within `PRESENT_WITHIN`, and it is not in safe mode (which takes no pairing code).
    A board on its setup network, on a wrong network or switched off has no link."""
    db = get_db()
    if db is None:
        return False
    try:
        doc = db[_SIGHTINGS].find_one({"_id": (node_id or "").strip()})
    except PyMongoError as exc:
        logger.warning("[NodeStore] sighting of %s not read: %s", node_id, exc)
        return False
    return bool(doc) and _is_online(doc) and not doc.get("safe")


def set_last_ir(node_id: str, code: str) -> Dict[str, Any]:
    """Record the last IR code a node captured in learn mode (cross-tenant)."""
    if get_db() is None:
        return {"ok": False, "error": "no_store"}
    try:
        r = get_db()[_COLL].update_one(
            {"node_id": (node_id or "").strip()},
            {"$set": {"last_ir": str(code).strip(), "last_ir_at": _now()}},
        )
        return {"ok": r.matched_count > 0}
    except Exception as e:  # noqa: BLE001
        logger.debug("[NodeStore] set_last_ir failed: %s", e)
        return {"ok": False, "error": "exception"}


def get_last_ir(node_id: str) -> Dict[str, Any]:
    """The last captured IR code for a node (tenant-scoped)."""
    coll = _coll()
    if coll is None:
        return {"ok": False, "error": "no_store"}
    d = coll.find_one({"node_id": (node_id or "").strip()})
    if d is None:
        return {"ok": False, "error": "not_found"}
    return {"ok": True, "code": d.get("last_ir", ""), "at": _iso(d.get("last_ir_at"))}

"""Device registry — per-tenant controllable devices as data, not code.

Only registered devices with validated actions can be actuated; unknown ones are
refused, never guessed. Pure data + validation: ``command_payload`` returns the
payload, the caller sends it. Collection ``sandy_devices``: name (slug), label,
room, control_type, transport ({"kind": "node", node_id, output}: an output on a
board the tenant paired, the only way a device is reached), meta, state, last_seen,
updated_at. `online` is not stored: it is read from the device's board each time
(`_with_presence`).
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from pymongo.errors import DuplicateKeyError, PyMongoError

from app.brain.matching import match_key
from app.utils.tenant_db import scoped
from app.db import configure, get_db

logger = logging.getLogger(__name__)

_COLL = "sandy_devices"

# Safety cap, not a product limit.
MAX_DEVICES = 500

# switch: on|off · dimmer: on|off|int in meta.min..max (no on|off with meta.levels_only) · enum: meta.values ·
# media: on|off|pause · cover: open|close|stop · ir: learned meta.buttons · text: free text
CONTROL_TYPES = frozenset({"switch", "dimmer", "enum", "media", "cover", "ir", "text"})

_MEDIA_ACTIONS = {"on", "off", "pause"}
_COVER_ACTIONS = {"open", "close", "stop"}
_SWITCH_ACTIONS = {"on", "off"}

_NAME_RE = re.compile(r"^[a-z0-9_]{1,40}$")


def init_device_store(mongo_db) -> None:
    configure(mongo_db)
    if mongo_db is None:
        return
    try:
        mongo_db[_COLL].create_index(
            [("user_id", 1), ("name", 1)], unique=True, background=True
        )
        logger.info("[DeviceStore] ready")
    except Exception as e:  # noqa: BLE001
        logger.warning("[DeviceStore] index skipped: %s", e)


def _coll():
    return scoped(get_db(), _COLL)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: Any) -> str:
    return dt.isoformat() if isinstance(dt, datetime) else ""


# ── Validation ──────────────────────────────────────────────────────────────

def _coerce_int(value: Any) -> Optional[int]:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _one_of(names: List[str], *said: str) -> str:
    """The one of ``names`` he or the model said: as it is, else spelled another way or with its
    «ال» («التشغيل» for «تشغيل»); "" when it is none of them, or several."""
    for word in said:
        if word in names:
            return word
    for word in said:
        want = _bare_name(word)
        hits = [n for n in names if want and _bare_name(n) == want]
        if len(hits) == 1:
            return hits[0]
    return ""


def _bare_name(name: str) -> str:
    key = match_key(name)
    return key[2:] if key.startswith("ال") and len(key) > 4 else key


def command_payload(device: Dict[str, Any], action: str,
                    value: Any = "") -> Dict[str, Any]:
    """Validate (action, value) for a device — the only place commands are vetted.

    {"ok": True, "payload": ...} or {"ok": False, "error": code, "allowed": [...]}.
    """
    ctype = str(device.get("control_type", "")).strip().lower()
    meta = device.get("meta") or {}
    action = str(action or "").strip().lower()
    raw = str(value or "").strip().lower()

    if ctype == "switch":
        if action in _SWITCH_ACTIONS:
            return {"ok": True, "payload": action}
        return {"ok": False, "error": "bad_action", "allowed": sorted(_SWITCH_ACTIONS)}

    if ctype == "dimmer":
        lo = _coerce_int(meta.get("min", 0)) or 0
        hi = _coerce_int(meta.get("max", 100))
        hi = 100 if hi is None else hi
        if action in _SWITCH_ACTIONS:
            # A level-only part (`meta.levels_only`): the board drops «on» or reads it as 0.
            if meta.get("levels_only"):
                return {"ok": False, "error": "bad_action", "allowed": [f"{lo}..{hi}"]}
            return {"ok": True, "payload": action}
        level = _coerce_int(value if action in ("set", "level", "") else action)
        if level is not None:
            return {"ok": True, "payload": str(max(lo, min(hi, level)))}
        return {"ok": False, "error": "bad_value",
                "allowed": ["on", "off", f"{lo}..{hi}"]}

    if ctype == "media":
        chosen = action if action in _MEDIA_ACTIONS else raw
        if chosen in _MEDIA_ACTIONS:
            return {"ok": True, "payload": chosen}
        return {"ok": False, "error": "bad_action", "allowed": sorted(_MEDIA_ACTIONS)}

    if ctype == "cover":
        chosen = action if action in _COVER_ACTIONS else raw
        if chosen in _COVER_ACTIONS:
            return {"ok": True, "payload": chosen}
        return {"ok": False, "error": "bad_action", "allowed": sorted(_COVER_ACTIONS)}

    if ctype == "text":
        # Free text: not lower-cased or matched against a list.
        text = str(value if value not in (None, "") else action)
        text = text.strip()
        if text.lower() in ("dismiss", "clear", ""):
            return {"ok": True, "payload": "dismiss"}
        # Bytes, not chars: the firmware buffer is 256 bytes and Arabic is multi-byte.
        limit = _coerce_int(meta.get("max_bytes", 255)) or 255
        if len(text.encode("utf-8")) > limit:
            return {"ok": False, "error": "too_long", "allowed": [f"<= {limit} bytes"]}
        text = text.replace("\n", " ").replace("\r", " ")
        return {"ok": True, "payload": "text:" + text}

    if ctype == "enum":
        values = [str(v).strip().lower() for v in (meta.get("values") or [])]
        chosen = _one_of(values, raw, action)
        if chosen:
            return {"ok": True, "payload": chosen}
        return {"ok": False, "error": "bad_value", "allowed": values}

    if ctype == "ir":
        buttons = {str(k).strip().lower(): v for k, v in (meta.get("buttons") or {}).items()}
        btn = _one_of(list(buttons), raw, action)
        # A name saved with no code (from an app before Dec 2026) has nothing to send.
        if btn and str(buttons[btn] or "").strip():
            return {"ok": True, "payload": str(buttons[btn]), "button": btn}
        return {"ok": False, "error": "not_learned", "allowed": sorted(buttons)}

    return {"ok": False, "error": "unknown_control_type", "allowed": sorted(CONTROL_TYPES)}


# ── Shaping ─────────────────────────────────────────────────────────────────

def _public(d: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": d.get("name", ""),
        "label": d.get("label", d.get("name", "")),
        "room": d.get("room", ""),
        "control_type": d.get("control_type", ""),
        "transport": d.get("transport", {}),
        "meta": d.get("meta", {}),
        "state": d.get("state", ""),
        "online": bool(d.get("online", False)),
        "last_seen": _iso(d.get("last_seen")),
    }


# ── CRUD ────────────────────────────────────────────────────────────────────

def _with_presence(docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Each device's `online`, from the board behind it, read now: nothing writes it on the
    device row. `board_gone` is set when its board's link is closed, and that is what refuses
    a command."""
    if not docs:
        return docs
    from app.features.node_store import list_nodes, part_present

    nodes = {n["node_id"]: n for n in list_nodes()}
    for d in docs:
        t = d.get("transport") or {}
        node = nodes.get(str(t.get("node_id") or ""))
        present = part_present(node, t.get("output"))
        d["online"], d["board_gone"] = present is True, present is False
    return docs


def _retired(d: Dict[str, Any]) -> bool:
    """A device on a retired board's output (`node_store.retired_output`): its row stays in
    the database and is passed over by every read, so nothing lists it or sends to it."""
    from app.features.node_store import retired_output

    return retired_output((d.get("transport") or {}).get("output"))


def list_devices() -> List[Dict[str, Any]]:
    coll = _coll()
    if coll is None:
        return []
    docs = [d for d in coll.find({}).sort("name", 1).limit(MAX_DEVICES) if not _retired(d)]
    return [_public(d) for d in _with_presence(docs)]


def get_device(name: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None:
        return None
    d = coll.find_one({"name": (name or "").strip().lower()})
    return _with_presence([d])[0] if d and not _retired(d) else None


def get_devices(names: List[str]) -> Dict[str, Dict[str, Any]]:
    """Several devices by name in one query, keyed by name (missing ones absent)."""
    coll = _coll()
    wanted = sorted({(n or "").strip().lower() for n in names if (n or "").strip()})
    if coll is None or not wanted:
        return {}
    docs = [d for d in coll.find({"name": {"$in": wanted}}).limit(len(wanted))
            if not _retired(d)]
    return {d["name"]: d for d in _with_presence(docs)}


def devices_on_output(output: str) -> List[Dict[str, Any]]:
    """This tenant's node devices on ``output`` (``buzzer``), one per paired node."""
    coll = _coll()
    output = (output or "").strip()
    if coll is None or not output:
        return []
    docs = list(coll.find({"transport.kind": "node", "transport.output": output}).limit(MAX_DEVICES))
    return _with_presence(docs)


def add_device(name: str, label: str, control_type: str,
               transport: Dict[str, Any], room: str = "",
               meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    coll = _coll()
    if coll is None:
        return {"ok": False, "error": "no_store"}
    name = (name or "").strip().lower()
    if not _NAME_RE.match(name):
        return {"ok": False, "error": "bad_name"}
    ctype = (control_type or "").strip().lower()
    if ctype not in CONTROL_TYPES:
        return {"ok": False, "error": "bad_control_type",
                "allowed": sorted(CONTROL_TYPES)}
    if not _valid_transport(transport):
        return {"ok": False, "error": "bad_transport"}
    if not _transport_owned(transport):
        return {"ok": False, "error": "node_not_paired"}
    if coll.find_one({"name": name}):
        return {"ok": False, "error": "exists"}
    try:
        coll.insert_one({
            "name": name,
            "label": (label or name).strip(),
            "room": (room or "").strip(),
            "control_type": ctype,
            "transport": transport,
            "meta": meta or {},
            "state": "",
            "updated_at": _now(),
        })
    except DuplicateKeyError:
        # Added between the check and the insert: two workers provisioning the same
        # heartbeat, or a hand-made device at that moment.
        return {"ok": False, "error": "exists"}
    return {"ok": True, "name": name}


def update_device(name: str, **fields: Any) -> Dict[str, Any]:
    coll = _coll()
    if coll is None:
        return {"ok": False, "error": "no_store"}
    name = (name or "").strip().lower()
    update: Dict[str, Any] = {}
    if "label" in fields and str(fields["label"]).strip():
        update["label"] = str(fields["label"]).strip()
    if "room" in fields:
        update["room"] = str(fields["room"]).strip()
    if "control_type" in fields:
        ctype = str(fields["control_type"]).strip().lower()
        if ctype not in CONTROL_TYPES:
            return {"ok": False, "error": "bad_control_type",
                    "allowed": sorted(CONTROL_TYPES)}
        update["control_type"] = ctype
    if "transport" in fields:
        if not _valid_transport(fields["transport"]):
            return {"ok": False, "error": "bad_transport"}
        if not _transport_owned(fields["transport"]):
            return {"ok": False, "error": "node_not_paired"}
        update["transport"] = fields["transport"]
    if "meta" in fields and isinstance(fields["meta"], dict):
        update["meta"] = fields["meta"]
    if not update:
        return {"ok": False, "error": "nothing_to_update"}
    update["updated_at"] = _now()
    r = coll.update_one({"name": name}, {"$set": update})
    if r.matched_count == 0:
        return {"ok": False, "error": "not_found"}
    return {"ok": True, "name": name}


def delete_device(name: str) -> Dict[str, Any]:
    coll = _coll()
    if coll is None:
        return {"ok": False, "error": "no_store"}
    name = (name or "").strip().lower()
    gone = coll.find_one_and_delete({"name": name})
    if gone is None:
        return {"ok": False, "error": "not_found"}
    # A part of a board comes back on its next beat: the board has it.
    from app.features.node_store import look_again
    look_again(str((gone.get("transport") or {}).get("node_id") or ""))
    return {"ok": True, "name": name}


def set_state(name: str, payload: str) -> None:
    """Record the last payload sent (best-effort, never raises); `state_at` is when, which
    keeps a heartbeat that left the board before it from writing over it."""
    coll = _coll()
    if coll is None:
        return
    try:
        now = _now()
        coll.update_one({"name": (name or "").strip().lower()},
                        {"$set": {"state": str(payload), "state_at": now, "updated_at": now}})
    except Exception as e:  # noqa: BLE001
        logger.debug("[DeviceStore] set_state failed for %s: %s", name, e)


def set_screen_state(node_id: str, payload: str) -> None:
    """What a node's screen now shows, for what is put on it outside a device command (a
    card, a picture): a reminder's timed dismiss (`schedule_runner._face_done`) reads it and
    leaves a screen that has moved on, since the board's dismiss takes those down too."""
    for d in devices_on_output("screen"):
        if str((d.get("transport") or {}).get("node_id") or "") == node_id:
            set_state(d["name"], payload)


# A command's state stands this long against the board's own report: a beat may have
# left the board before the command reached it.
BOARD_STATE_GRACE_S = 15


def set_board_states(node_id: str, states: Dict[str, str]) -> int:
    """What the board says its outputs are now (`{output: state}`), on this tenant's devices
    of that node; a state set by a command in the last `BOARD_STATE_GRACE_S` is left alone.
    One read a heartbeat, and writes only for what changed."""
    coll = _coll()
    node_id = (node_id or "").strip()
    if coll is None or not node_id or not states:
        return 0
    cutoff = _now() - timedelta(seconds=BOARD_STATE_GRACE_S)
    changed = 0
    try:
        # One read first: most beats change nothing. The write keeps its own guard, for a command
        # that lands between the two.
        now_on = {str(d["transport"].get("output")): d.get("state") for d in coll.find(
            {"transport.kind": "node", "transport.node_id": node_id,
             "transport.output": {"$in": list(states)}},
            {"transport": 1, "state": 1}).limit(MAX_DEVICES)}
        for output, state in states.items():
            if output not in now_on or now_on[output] == state:
                continue
            r = coll.update_one(
                {"transport.kind": "node", "transport.node_id": node_id,
                 "transport.output": output, "state": {"$ne": state},
                 "$or": [{"state_at": {"$exists": False}}, {"state_at": {"$lt": cutoff}}]},
                {"$set": {"state": state, "updated_at": _now()}})
            changed += int(getattr(r, "modified_count", 0) or 0)
    except PyMongoError as exc:
        logger.warning("[DeviceStore] board states for %s not kept: %s", node_id, exc)
    return changed


# What a scene can put back: a learned IR code toggles and a screen's text is a message,
# so neither is replayed.
_NOT_RESTORED = ("ir", "text")


def keep_before_scene(planned: Dict[str, str]) -> None:
    """Remember the state of the devices a scene is about to set (`planned`: name → the
    payload it sends) as it is now (`before_scene`), dropping the last scene's, so «رجّعي
    الغرفة زي ما كانت» can put it back. A device already as this scene sets it keeps what
    was kept before: applying the same scene twice (two taps, a repeated voice command)
    would otherwise keep the scene's own state, and the restore would change nothing."""
    coll = _coll()
    if coll is None:
        return
    kept = []
    for name, d in get_devices(list(planned)).items():
        if d.get("control_type") in _NOT_RESTORED:
            continue
        if "before_scene" in d and d.get("state") == planned[name]:
            kept.append(name)
        else:
            # "" for one whose state is not known: the restore says so.
            coll.update_one({"name": name}, {"$set": {"before_scene": d.get("state") or ""}})
            kept.append(name)
    coll.update_many({"before_scene": {"$exists": True}, "name": {"$nin": kept}},
                     {"$unset": {"before_scene": ""}})


def before_scene() -> List[Dict[str, str]]:
    """The kept states as scene actions ({device, value}), value "" where it was not known."""
    coll = _coll()
    if coll is None:
        return []
    return [{"device": d["name"], "value": d["before_scene"]}
            for d in coll.find({"before_scene": {"$exists": True}}).limit(MAX_DEVICES)]


def forget_before_scene(names: List[str]) -> None:
    """These devices are back as they were."""
    coll = _coll()
    if coll is not None and names:
        coll.update_many({"name": {"$in": names}}, {"$unset": {"before_scene": ""}})


def learn_ir_button(name: str, button: str, code: str) -> Dict[str, Any]:
    coll = _coll()
    if coll is None:
        return {"ok": False, "error": "no_store"}
    d = get_device(name)
    if d is None:
        return {"ok": False, "error": "not_found"}
    if d.get("control_type") != "ir":
        return {"ok": False, "error": "not_ir"}
    button = (button or "").strip().lower()
    if not button or not str(code).strip():
        return {"ok": False, "error": "bad_button"}
    meta = d.get("meta") or {}
    buttons = dict(meta.get("buttons") or {})
    buttons[button] = str(code).strip()
    meta["buttons"] = buttons
    coll.update_one({"name": d["name"]},
                    {"$set": {"meta": meta, "updated_at": _now()}})
    return {"ok": True, "name": d["name"], "button": button}


def delete_devices_for_node(node_id: str) -> Optional[int]:
    """Remove this tenant's devices that go through a node (on unpair); how many, or None
    when the delete failed, so the release stops instead of leaving them behind."""
    coll = _coll()
    node_id = (node_id or "").strip()
    if coll is None or not node_id:
        return None
    try:
        r = coll.delete_many({"transport.kind": "node",
                              "transport.node_id": node_id})
        return int(getattr(r, "deleted_count", 0) or 0)
    except PyMongoError as exc:
        logger.warning("[device_store] releasing devices for %s failed: %s",
                       node_id, exc)
        return None


def device_address(device: Dict[str, Any]) -> Optional[str]:
    """Where a device is reached (``<node_id>/<output>``), from its transport; None when it is
    not whole, and for a retired board's."""
    if _retired(device):
        return None
    t = device.get("transport") or {}
    node_id = str(t.get("node_id", "")).strip()
    output = str(t.get("output", "")).strip()
    return f"{node_id}/{output}" if node_id and output else None


def _address_query(address: str) -> Dict[str, Any]:
    """device_address() run backwards, so ownership is one indexed lookup.

    If the two ever disagree the actuation is refused (a test pins them equal).
    """
    node_id, _, output = address.partition("/")
    if not node_id or not output:
        return {"_id": {"$exists": False}}   # can match nothing
    return {"transport.kind": "node",
            "transport.node_id": node_id,
            "transport.output": output}


def tenant_owns_address(address: str) -> bool:
    """True when ``address`` actuates a device of the current tenant on a node the tenant
    still has paired (the scoped reads are the check). The node is asked too: a device row
    left behind by a release that failed halfway must not drive a robot sold on."""
    coll = _coll()
    if coll is None:
        return False
    address = (address or "").strip()
    if not address:
        return False
    query = _address_query(address)
    from app.features.node_store import retired_output
    if retired_output(query.get("transport.output")):
        return False
    try:
        if coll.find_one(query, {"_id": 1}) is None:
            return False
        from app.features.node_store import get_node
        return get_node(query["transport.node_id"]) is not None
    except Exception as e:  # noqa: BLE001 — a lookup failure must not actuate
        logger.warning("[DeviceStore] ownership check failed for %s: %s", address, e)
        return False


def _valid_transport(transport: Any) -> bool:
    """Only an output on a node: nothing else is ever sent to."""
    if not isinstance(transport, dict):
        return False
    from app.features.node_store import retired_output

    output = str(transport.get("output", "")).strip()
    return (str(transport.get("kind", "")).strip().lower() == "node"
            and bool(str(transport.get("node_id", "")).strip())
            and bool(output) and not retired_output(output))


def _transport_owned(transport: Any) -> bool:
    """A ``node`` transport must point at a node this tenant paired."""
    t = transport if isinstance(transport, dict) else {}
    node_id = str(t.get("node_id", "")).strip()
    if not node_id:
        return False
    try:
        from app.features import node_store
        return node_store.get_node(node_id) is not None
    except Exception as e:  # noqa: BLE001
        logger.warning("[DeviceStore] node ownership check failed: %s", e)
        return False

"""Scenes (sandy_scenes): a label plus a list of {device, value} actions.

apply_scene sends each action to the owner's registered devices and also returns the
list. An action names a device of the registry, or the one word scenes were written in
before devices were rows that still has a board (`_LEGACY`), read as the device on that
output. The room board's old words (light, music, fan...) are plain unknown names now.

Behind the `scenes` switch (14 Dec 2026, the owner's word: off until there are real devices
again). Off, nothing offers or starts a scene: the chat's and the call's `scene_apply` and
`room_restore` are not offered and refuse, the focus session starts and ends none, and
`/api/features` leaves `scenes` out of `on` so the app hides them. The code and the stored
scenes stay.
"""

from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional


from pymongo.errors import DuplicateKeyError

from app.blocks import _base, schedules
from app.brain import lang
from app.db import configure, get_db
from app.utils import flags
from app.utils.tenant_db import scoped

logger = logging.getLogger(__name__)

SWITCH = "scenes"
# The tools that start, take back, save or delete a scene: offered only with the switch on.
TOOLS = ("scene_apply", "room_restore", "scene_save", "scene_delete")


def offered(user_id: str) -> bool:
    return bool(user_id) and flags.on(SWITCH, str(user_id))

# The word scenes saved before devices were rows still use: the output it means and what
# to call it when it is passed over.
_LEGACY: Dict[str, tuple] = {
    "buzzer": ("buzzer", "جرس ساندي"),
}
_COLL = "sandy_scenes"

# سقف أمان، مش حد منتج.
MAX_SCENES = 200
# A revert the device misses is retried a minute later, this many times in all.
MAX_TIMER_TRIES = 5

def init_scene_store(mongo_db) -> None:
    configure(mongo_db)
    if mongo_db is None:
        return
    try:
        mongo_db[_COLL].create_index(
            [("user_id", 1), ("name", 1)], unique=True, background=True
        )
        logger.info("[SceneStore] ready")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[SceneStore] index skipped: {e}")


def _coll():
    return scoped(get_db(), _COLL)


# A scene's own reverts; a timed device command the user asked for («طفّي المكيف بعد
# ساعة», `payload.asked`) is not the scene's to cancel.
_SCENE_TIMERS = {"kind": "scene", "status": "pending", "payload.asked": {"$ne": True}}


def _now():
    return datetime.now(timezone.utc)


def _clean_actions(actions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keep only valid actions.

    An action is {device, value} plus optional `for_min` (revert after N minutes)
    and `then` (revert value, default "off"). `device` is a registry device name or
    a legacy word; the value is validated on apply, against the device itself.
    """
    out: List[Dict[str, Any]] = []
    for a in actions if isinstance(actions, list) else []:
        if not isinstance(a, dict):
            continue
        dev = str(a.get("device", "")).strip().lower()
        payload = str(a.get("value", "")).strip()
        if not dev or not payload:
            continue
        item: Dict[str, Any] = {"device": dev, "value": payload}
        try:
            for_min = int(a.get("for_min", 0) or 0)
        except (TypeError, ValueError):
            for_min = 0
        if for_min > 0:
            item["for_min"] = min(720, for_min)
            item["then"] = str(a.get("then", "off")).strip() or "off"
        out.append(item)
    return out


def _public(d: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "name": d.get("name", ""),
        "label": d.get("label", d.get("name", "")),
        "icon": d.get("icon", "🎛️"),
        "actions": d.get("actions", []),
    }


def list_scenes() -> List[Dict[str, Any]]:
    """Every scene, oldest first, its legacy words shown as the devices they mean (so the
    editor shows and saves real devices); a word no device answers to is left as it is."""
    coll = _coll()
    if coll is None:
        return []
    targets = _legacy_targets()
    out = []
    for d in coll.find({}).sort("_id", 1).limit(MAX_SCENES):
        sc = _public(d)
        sc["actions"] = [_as_device(a, targets) for a in sc["actions"]]
        out.append(sc)
    return out


def _as_device(action: Dict[str, Any], targets: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    device = targets.get(str(action.get("device") or "").strip().lower())
    if device is None:
        return action
    shown = {**action, "device": device["name"],
             "value": _value_for(device, str(action.get("value") or ""))}
    if "then" in action:
        shown["then"] = _value_for(device, str(action["then"]))
    return shown


def get_scene(name: str) -> Optional[Dict[str, Any]]:
    coll = _coll()
    if coll is None:
        return None
    d = coll.find_one({"name": (name or "").strip().lower()})
    return _public(d) if d else None


def set_scene_actions(name: str, actions: List[Dict[str, str]]) -> Dict[str, Any]:
    coll = _coll()
    if coll is None:
        return {"ok": False}
    name = (name or "").strip().lower()
    if not name:
        return {"ok": False, "error": "empty_name"}
    if not coll.update_one(
        {"name": name},
        {"$set": {"actions": _clean_actions(actions), "updated_at": _now()}},
    ).matched_count:
        return {"ok": False, "error": "not_found"}
    return {"ok": True, "name": name}


def add_scene(name: str, label: str = "", icon: str = "🎛️",
              actions: Optional[List[Dict[str, str]]] = None) -> Dict[str, Any]:
    coll = _coll()
    if coll is None:
        return {"ok": False}
    name = (name or "").strip().lower()
    if not name:
        return {"ok": False, "error": "empty_name"}
    if coll.find_one({"name": name}):
        return {"ok": False, "error": "exists"}
    try:
        coll.insert_one({
            "name": name,
            "label": (label or name).strip(),
            "icon": (icon or "🎛️").strip(),
            "actions": _clean_actions(actions or []),
            "updated_at": _now(),
        })
    except DuplicateKeyError:       # the same tap, twice at once
        return {"ok": False, "error": "exists"}
    return {"ok": True, "name": name}


def unknown_devices(actions: List[Dict[str, Any]]) -> List[str]:
    """The device names in `actions` that are neither one of his devices nor a legacy word,
    so a scene saved from talk never holds a device he does not have."""
    from app.features.device_store import get_devices

    names = [str(a.get("device", "")).strip().lower() for a in _clean_actions(actions)]
    known = get_devices(names)
    return [n for n in dict.fromkeys(names) if n not in known and n not in _LEGACY]


def not_taken(actions: List[Dict[str, Any]]) -> Optional[tuple]:
    """(the device's label, what it does take) for the first value its device cannot do; None when
    each can, so a scene is not saved that would fail when he runs it."""
    from app.features.device_store import command_payload

    for device, value in _resolve(_clean_actions(actions))[0]:
        if _payload(device, value) is None:
            return device.get("label") or device["name"], command_payload(device, "set", value).get("allowed") or []
    return None


def delete_scene(name: str) -> Dict[str, Any]:
    """Delete a scene."""
    coll = _coll()
    if coll is None:
        return {"ok": False}
    name = (name or "").strip().lower()
    if coll.delete_one({"name": name}).deleted_count == 0:
        return {"ok": False, "error": "not_found"}
    return {"ok": True, "deleted": True, "name": name}


def apply_scene(name: str) -> Dict[str, Any]:
    """Run a scene on the owner's devices and return its actions (callers like Shortcuts may run them).

    Re-applying any scene cancels pending reverts and schedules this scene's `for_min`
    ones as `scene` rows in sandy_schedules, which the schedule runner fires.
    """
    sc = get_scene(name)
    if not sc:
        return {"ok": False, "error": "not_found"}

    resolved, skipped, unknown = _resolve(sc["actions"])
    timers = 0
    pending = _base.coll(_base.SCHEDULES)
    if pending is not None:
        pending.update_many(_SCENE_TIMERS,
                            {"$set": {"status": "cancelled"}})
        now = _now()
        for a in sc["actions"]:
            if a.get("for_min") and schedules.add(
                    "scene", f"{a['device']} → {a['then']}",
                    now + timedelta(minutes=a["for_min"]),
                    {"device": a["device"], "value": a["then"]}):
                timers += 1
    from app.features.device_store import keep_before_scene

    keep_before_scene({device["name"]: payload for device, value in resolved
                       if (payload := _payload(device, value)) is not None})
    r = _send(resolved)

    return {
        "ok": True,
        "name": sc["name"],
        "label": sc["label"],
        "timers": timers,
        **r,
        "missed": unknown + r["missed"],
        "skipped": skipped,
        "actions": sc["actions"],
    }


def _labels(names: List[str]) -> List[str]:
    from app.features.device_store import get_devices
    return [d.get("label") or n for n, d in get_devices(names).items()]


def restore_room() -> Dict[str, Any]:
    """Puts the devices the last scene changed back as they were, and drops its timers. One that
    did not take it keeps what it was, so asking again finishes the rest."""
    from app.features.device_store import before_scene, forget_before_scene

    kept = before_scene()
    actions = [a for a in kept if a["value"]]
    not_known = _labels([a["device"] for a in kept if not a["value"]])
    if not actions:
        return {"ok": False, "error": "nothing_kept", **({"not_known": not_known} if not_known else {})}
    pending = _base.coll(_base.SCHEDULES)
    if pending is not None:
        pending.update_many(_SCENE_TIMERS,
                            {"$set": {"status": "cancelled"}})
    r = _actuate(actions)
    forget_before_scene(r["took"])
    return {"ok": True, **r, "not_known": not_known}


def _legacy_targets() -> Dict[str, Dict[str, Any]]:
    """Each legacy word that one device of this tenant answers to (its output), by word.
    Several devices on one output is a guess, so that word is left out."""
    from app.features.device_store import devices_on_output

    targets = {}
    for word, (output, _label) in _LEGACY.items():
        hits = devices_on_output(output)
        if len(hits) == 1:
            targets[word] = hits[0]
    return targets


def _value_for(device: Dict[str, Any], value: str) -> str:
    """A value as this device takes it: a level on a switch is on or off."""
    v = value.strip().lower()
    if device.get("control_type") == "switch" and v.isdigit():
        return "on" if int(v) > 0 else "off"
    return value.strip()


def _resolve(actions: List[Dict[str, Any]]) -> tuple:
    """(each action as [device, value], legacy words no device answers to, by their Arabic
    name, names that are not a device)."""
    from app.features.device_store import get_devices

    names = [str(a.get("device") or "").strip().lower() for a in actions or []]
    targets = _legacy_targets() if any(n in _LEGACY for n in names) else {}
    try:
        devices = get_devices([n for n in names if n not in _LEGACY])
    except Exception as exc:  # noqa: BLE001
        logger.debug("[SceneStore] device lookup failed: %s", exc)
        devices = {}
    resolved, skipped, unknown = [], [], []
    for name, a in zip(names, actions or []):
        if not name:
            continue
        device = targets.get(name) if name in _LEGACY else devices.get(name)
        if device is None:
            if name in _LEGACY:
                skipped.append(_LEGACY[name][1])
            else:
                unknown.append(name if re.search("[ء-ي]", name) else lang.say("scene_gone_device"))
            continue
        resolved.append([device, _value_for(device, str(a.get("value") or ""))])
    return resolved, list(dict.fromkeys(skipped)), list(dict.fromkeys(unknown))


def _actuate(actions: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Send each action to its device: {sent, missed (not reached or not a device),
    offline (labels of the devices whose board is gone), skipped (legacy words no device
    answers to)}. Whatever cannot go is passed over; the rest still go."""
    resolved, skipped, unknown = _resolve(actions)
    r = _send(resolved)
    return {**r, "missed": unknown + r["missed"], "skipped": skipped}


def _payload(device: Dict[str, Any], value: str) -> Optional[str]:
    """What the device is sent for this value, through the same gate as the device tool."""
    from app.features.device_store import command_payload

    res = command_payload(device, value, value)
    if not res.get("ok"):
        res = command_payload(device, "set", value)
    return res["payload"] if res.get("ok") else None


def _send(resolved: List[list]) -> Dict[str, Any]:
    """Send each [device, value]; {sent, took (names), missed (labels), offline (labels), unsure
    (one gave no answer: it may have happened)}."""
    from app.features.device_store import device_address, set_state
    from app.integrations.robot_link import get_robot_link

    took_it, missed, offline = [], [], []
    unsure = False
    for device, value in resolved:
        label = device.get("label") or device["name"]
        try:
            payload = _payload(device, value)
            if payload is None:
                missed.append(label)
                continue
            if device.get("board_gone"):
                offline.append(label)
                continue
            took = get_robot_link().send_to_device(device_address(device), payload)
            if took:
                set_state(device["name"], payload)
                took_it.append(device["name"])
            elif took.why == "offline":
                offline.append(label)
            else:
                missed.append(label)
                unsure = unsure or took.why == "no_answer"
        except Exception as exc:  # noqa: BLE001
            logger.debug("[SceneStore] %s failed: %s", device.get("name"), exc)
            missed.append(label)
    return {"sent": len(took_it), "took": took_it, "missed": missed, "offline": offline,
            "unsure": unsure}

"""Turn a node's declared outputs (said as its control link opens) into devices its owner can use.

PART_CATALOGUE is presentation only: nothing appears for an output the board
didn't declare. Provisioning is additive and never touches labels or rooms the
owner set; control types and enum values follow the firmware.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from app.brain import lang

logger = logging.getLogger(__name__)

# The display's 25 expressions, in firmware MOOD_MAP order (brain-core/main/sandy_commands.c).
ROBOT_MOODS = [
    "idle", "happy", "curious", "sad", "alert", "surprised", "big_happy",
    "focused", "bored", "excited", "love", "angry", "confused", "thinking",
    "sleepy", "shy", "proud", "worried", "playful", "calm", "grumpy",
    "hopeful", "grateful", "disappointed", "silly",
]

ROBOT_MELODIES = [
    "boot", "happy", "curious", "sad", "alert", "error",
    "focus_start", "focus_break", "focus_end",
    "hello", "bye", "yes", "no", "thinking", "celebrate", "notify", "lowbatt",
]

ROBOT_GESTURES = [
    "nod", "shake", "tilt", "scan", "dance",
    "wake", "sleep", "look_left", "look_right", "center",
]

# أول أربعة مؤشّر خصوصية (الأبيض = الصوت طالع من الغرفة)؛ اللوح بيرفض المؤثرات وقت الجلسة الحيّة.
ROBOT_LED = [
    "off", "idle", "listening", "talking",
    "rainbow", "breathe", "pulse", "blink", "fire",
    "police", "party", "sunrise", "ocean", "candle", "solid",
]

# output id -> how to present it. `name` is the device slug, unique per tenant.
# `levels_only`: a dimmer the board takes only a number for (an angle, a gain, a volume);
# «on»/«off» there is refused rather than sent, and the app draws no switch.
# `watch`: the name the part's fault has in the heartbeat's `faults` (`status_faults_json`); a
# part with none is there but the board cannot tell whether it works (`features/self_state`).
# `part_of`: a control of another part (a mic's gain), not a part of its own.
# `unit`: what a level counts, for the app to write beside it in his language (`deg` an
# angle, `percent` a share of the most); a code, never words.
PART_CATALOGUE: Dict[str, Dict[str, Any]] = {
    "mood": {
        "part_of": "screen",
        "name": "sandy_face", "label": "وش ساندي", "label_en": "Sandy's face", "control_type": "enum",
        "meta": {"values": ROBOT_MOODS},
    },
    "gesture": {
        "part_of": "servo",
        "name": "sandy_gesture", "label": "حركات ساندي", "label_en": "Sandy's gestures", "control_type": "enum",
        # `momentary`: the values that are one-shot commands, drawn as buttons (a picker
        # sends only when its value changes, so the same one twice was nothing).
        "meta": {"values": ROBOT_GESTURES, "momentary": ROBOT_GESTURES},
    },
    "servo": {
        "watch": "neck",
        "name": "sandy_head", "label": "رقبة ساندي", "label_en": "Sandy's neck", "control_type": "dimmer",
        # Degrees: 90 is centre.
        "meta": {"min": 0, "max": 180, "levels_only": True, "unit": "deg"},
    },
    "led": {
        "name": "sandy_led", "label": "إضاءة ساندي", "label_en": "Sandy's light", "control_type": "enum",
        "meta": {"values": ROBOT_LED},
    },
    "screen_size": {
        "part_of": "screen",
        "name": "sandy_screen_size", "label": "حجم الكتابة", "label_en": "Text size",
        "control_type": "enum",
        "meta": {"values": ["small", "medium", "large"]},
    },
    "screen": {
        "watch": "screen",
        "name": "sandy_screen", "label": "شاشة ساندي", "label_en": "Sandy's screen", "control_type": "text",
        # نص حر؛ القيمة `dismiss` بتشيله وبترجّع الوش.
        "meta": {"placeholder": "اكتب اللي بدك يظهر ع وشها", "max_bytes": 255},
    },
    "buzzer": {
        "name": "sandy_buzzer", "label": "جرس ساندي", "label_en": "Sandy's chime", "control_type": "enum",
        "meta": {"values": ROBOT_MELODIES, "momentary": ROBOT_MELODIES},
    },
    "mic_l": {
        "watch": "voice",
        "name": "sandy_mic_left", "label": "المايك الشمال", "label_en": "Left mic", "control_type": "switch",
    },
    "mic_r": {
        "watch": "voice",
        "name": "sandy_mic_right", "label": "المايك اليمين", "label_en": "Right mic", "control_type": "switch",
    },
    "mic_l_gain": {
        "part_of": "mic_l",
        "name": "sandy_mic_left_gain", "label": "مكسب المايك الشمال", "label_en": "Left mic gain",
        "control_type": "dimmer",
        # 100 is unity; the firmware also clamps at 300.
        "meta": {"min": 0, "max": 300, "levels_only": True, "unit": "percent"},
    },
    "mic_r_gain": {
        "part_of": "mic_r",
        "name": "sandy_mic_right_gain", "label": "مكسب المايك اليمين", "label_en": "Right mic gain",
        "control_type": "dimmer", "meta": {"min": 0, "max": 300, "levels_only": True, "unit": "percent"},
    },
    "volume": {
        "watch": "voice",
        "name": "sandy_volume", "label": "صوت ساندي", "label_en": "Sandy's volume", "control_type": "dimmer",
        "meta": {"min": 0, "max": 100, "levels_only": True, "unit": "percent"},
    },
    "speaker_test": {
        "part_of": "volume",
        "name": "sandy_speaker_test", "label": "أصوات السماعة", "label_en": "Speaker sounds", "control_type": "enum",
        "meta": {"values": ["beep", "chime", "alert", "sweep", "soft", "happy"],
                 "momentary": ["beep", "chime", "alert", "sweep", "soft", "happy"]},
    },

    # Only a board whose distance sensor answered declares it (`sandy_range.c`).
    "near": {
        "name": "sandy_near", "label": "تصحى لما حدا يقرّب", "label_en": "Wakes when someone comes near",
        "control_type": "switch",
    },

    # Which of her two looks her screen shows; off, the one she always had (`sandy_face_switch.c`).
    "new_look": {
        "name": "sandy_new_look", "label": "شكل ساندي الجديد", "label_en": "Sandy's new look",
        "control_type": "switch", "part_of": "screen",
    },

    "ir": {
        "name": "sandy_ir", "label": "ريموت ساندي", "label_en": "Sandy's remote", "control_type": "ir",
        # بلا `meta` بالقصد: الأزرار بيتعلّمها المالك، وميتا الكتالوج بتندمج بكل
        # نبضة، فحتى `{"buttons": {}}` كانت رح تدهس أزراره.
    },

}

# The room the robot's parts go in, in its owner's language.
ROBOT_ROOM = {"ar": "ساندي", "en": "Sandy"}


def provision_from_outputs(node_id: str, outputs: List[Dict[str, Any]],
                           label: str = "") -> Dict[str, Any]:
    """Register a device for each catalogued output this node reports.

    Runs inside the owner's tenant; returns a summary rather than raising (heartbeat path).
    """
    from app.features.device_store import add_device, get_devices

    node_id = (node_id or "").strip()
    if not node_id or not isinstance(outputs, list):
        return {"ok": False, "error": "bad_input"}

    # One read for all outputs: this runs on every heartbeat.
    existing_by_name = get_devices([
        PART_CATALOGUE[str(o.get("id", "")).strip()]["name"]
        for o in outputs
        if isinstance(o, dict) and str(o.get("id", "")).strip() in PART_CATALOGUE
    ])

    added: List[str] = []
    refreshed: List[str] = []
    skipped: List[str] = []

    for out in outputs:
        if not isinstance(out, dict):
            continue
        oid = str(out.get("id", "")).strip()
        spec = PART_CATALOGUE.get(oid)
        if spec is None:
            # Newer firmware may declare parts we don't know yet; ignore them.
            skipped.append(oid)
            continue

        name = spec["name"]
        existing = existing_by_name.get(name)
        if existing is not None:
            if _refresh_from_catalogue(name, existing, spec):
                refreshed.append(name)
            continue   # already provisioned; the owner keeps their label and room

        res = add_device(
            name=name,
            label=spec["label_en"] if lang.current() == lang.EN else spec["label"],
            control_type=spec["control_type"],
            transport={"kind": "node", "node_id": node_id, "output": oid},
            room=(label or ROBOT_ROOM[lang.current()]),
            meta=spec.get("meta", {}),
        )
        if res.get("ok"):
            added.append(name)
        else:
            if res.get("error") != "exists":
                logger.warning("[provision] %s failed: %s", name, res.get("error"))

    if added:
        logger.info("[provision] node %s: added %s", node_id, ", ".join(added))
    if refreshed:
        logger.info("[provision] node %s: refreshed %s", node_id, ", ".join(refreshed))
    return {"ok": True, "added": added, "refreshed": refreshed,
            "unknown_outputs": skipped}


def _refresh_from_catalogue(name: str, existing: Dict[str, Any],
                        spec: Dict[str, Any]) -> bool:
    """Bring an existing device's control type and catalogue meta in line; owner's label/room untouched.

    Writes only real differences: this runs on every heartbeat.
    """
    from app.features.device_store import update_device

    patch: Dict[str, Any] = {}

    want_type = spec.get("control_type")
    if want_type and existing.get("control_type") != want_type:
        patch["control_type"] = want_type

    # Merged, not replaced: other meta keys are the owner's.
    catalogue_meta = spec.get("meta") or {}
    if catalogue_meta:
        current = existing.get("meta") or {}
        if not isinstance(current, dict):
            current = {}
        if not all(current.get(k) == v for k, v in catalogue_meta.items()):
            patch["meta"] = {**current, **catalogue_meta}

    if not patch:
        return False

    res = update_device(name, **patch)
    if not res.get("ok"):
        logger.warning("[provision] refresh %s failed: %s", name, res.get("error"))
        return False
    logger.info("[provision] %s brought in line with the catalogue: %s",
                name, ", ".join(sorted(patch)))
    return True


def board_states(telemetry: Dict[str, Any]) -> Dict[str, str]:
    """The brain's heartbeat read as its outputs' states: the volume and the mics' gain as
    levels, a mic as on unless muted, the switches of the distance sensor and of her look. Only
    what the heartbeat carries."""
    tel = telemetry if isinstance(telemetry, dict) else {}
    states: Dict[str, str] = {}
    for key in ("volume", "mic_l_gain", "mic_r_gain"):
        if isinstance(tel.get(key), int) and not isinstance(tel.get(key), bool):
            states[key] = str(tel[key])
    for mic in ("mic_l", "mic_r"):
        if isinstance(tel.get(f"{mic}_muted"), bool):
            states[mic] = "off" if tel[f"{mic}_muted"] else "on"
    for part in ("near", "new_look"):
        if isinstance(tel.get(f"{part}_on"), bool):
            states[part] = "on" if tel[f"{part}_on"] else "off"
    return states


def states_for_owner(node_id: str, owner_id: str, telemetry: Dict[str, Any]) -> int:
    """`board_states` written on the node owner's devices, from the tenant-less heartbeat
    thread (the owner comes from the node document, as for provisioning)."""
    from app.features.device_store import set_board_states
    from app.utils.user_profiles import active_user_profile_context, as_user

    states = board_states(telemetry)
    if not owner_id or not states:
        return 0
    with active_user_profile_context(as_user(owner_id)):
        return set_board_states(node_id, states)


def provision_for_owner(node_id: str, owner_id: str,
                        outputs: List[Dict[str, Any]],
                        label: str = "") -> Dict[str, Any]:
    """Provision in the node owner's tenant, from the tenant-less heartbeat thread.

    The owner comes from the node document, so a heartbeat can't nominate its own owner.
    """
    from app.utils.user_profiles import active_user_profile_context, as_user

    if not owner_id:
        return {"ok": False, "error": "no_owner"}
    # Its parts are named in the owner's language (only when first made; a rename stays).
    with active_user_profile_context(as_user(owner_id)), lang.using(lang.for_user(owner_id)):
        done = provision_from_outputs(node_id, outputs, label)
        from app.features.device_store import delete_devices_for_node
        from app.features.node_store import get_node
        if done.get("added") and get_node(node_id) is None:
            delete_devices_for_node(node_id)   # released while its parts were being made
        return done

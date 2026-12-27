"""Tools that act outside the blocks: devices, scenes, the web, the weather, images.

A device is actuated only after `command_payload` validates the action and
`send_to_device` finds the address in the caller's own registry; an unknown device
or action is refused with what is available, never guessed.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from app.brain import device_words, lang, takeback
from app.brain import when as W
from app.brain.ctx import TurnCtx
from app.brain.matching import match_key

logger = logging.getLogger(__name__)


def _no(reply: str) -> Dict[str, Any]:
    """A refusal the user hears: the tool ran and the answer is no."""
    return {"ok": False, "reply": reply}


def _resolve_device(name: str) -> Optional[Dict[str, Any]]:
    """A registered device by its slug or (case-insensitive) label."""
    from app.features.device_store import get_device, list_devices

    name = (name or "").strip().lower()
    if not name:
        return None
    device = get_device(name)
    if device is not None:
        return device
    known = list_devices()
    for said in (lambda t: t.strip().lower(), match_key):
        hits = [d for d in known if said(d.get("label", "")) and said(d.get("label", "")) == said(name)]
        if hits:
            # Spelled otherwise («اللمبه»): only when one device of his is called that.
            return get_device(hits[0]["name"]) if said is not match_key or len(hits) == 1 else None
    return None


def _named_in(said: str) -> Optional[Dict[str, Any]]:
    """The one device he named whole in ``said`` («طفي إضاءة ساندي»), when the call named it by a
    part of its name; None when it is none or several."""
    from app.features.device_store import get_device, list_devices

    words = f" {match_key(said)} "
    hits = [d for d in list_devices() if (key := match_key(d.get("label", "")))
            and (f" {key} " in words or f" و{key} " in words)]
    return get_device(hits[0]["name"]) if len(hits) == 1 else None

def offline_line(label: str) -> str:
    """A device whose board is gone: not «it did not work», which reads as a fault to retry."""
    return lang.say("device_offline", label=label)


def _targets(args: Dict[str, Any], said: str = "") -> Tuple[List[Dict[str, Any]], List[str]]:
    """(devices, names not found) for one `device`, a list of `devices`, or a `room`;
    ``said`` is his message, which settles a single name that is not one of his (`_named_in`)."""
    from app.features.device_store import get_device, list_devices

    if args.get("room"):
        room = str(args["room"]).strip().lower()
        hits = [get_device(d["name"]) for d in list_devices()
                if str(d.get("room") or "").strip().lower() == room]
        return [d for d in hits if d], ([] if hits else [str(args["room"])])
    names = args.get("devices") if isinstance(args.get("devices"), list) else [args.get("device", "")]
    found, missing = [], []
    for n in names:
        d = _resolve_device(str(n or "")) or (_named_in(said) if len(names) == 1 else None)
        (found.append(d) if d else missing.append(str(n or "")))
    return found, missing


def _relative(device: Dict[str, Any], by: Any) -> Optional[str]:
    """A dimmer's level moved by ``by`` from where it is («خفّفي شوي» = -20)."""
    try:
        step = int(by)
    except (TypeError, ValueError):
        return None
    meta = device.get("meta") or {}
    lo, hi = int(meta.get("min", 0) or 0), int(meta.get("max", 100) or 100)
    state = str(device.get("state") or "").strip().lower()
    now = int(state) if state.isdigit() else (hi if state == "on" else lo)
    return str(max(lo, min(hi, now + step)))


def _actuate_one(device: Dict[str, Any], action: str, value: Any) -> Tuple[Optional[bool], str]:
    """(it happened, what to say). Not sent means not done, and the reply says so; None: sent,
    and whether it happened is not known."""
    from app.features.device_store import command_payload, device_address, set_state
    from app.integrations.robot_link import get_robot_link

    label = device.get("label", device.get("name", ""))
    res = command_payload(device, action, value)
    if not res.get("ok"):
        return False, lang.say("device_not_allowed", label=label, allowed=device_words.allowed(res.get("allowed") or []))
    payload = res["payload"]
    address = device_address(device)
    if not address:
        return False, lang.say("device_not_sent", label=label)
    if device.get("board_gone"):
        # Its board is not there: nothing to send it to.
        return False, offline_line(label)
    sent = get_robot_link().send_to_device(address, payload)
    if sent.why == "offline":
        return False, offline_line(label)
    if sent.why == "no_answer":
        return None, lang.say("device_no_answer", label=label)
    if not sent:
        return False, lang.say("device_not_sent", label=label)
    set_state(device["name"], payload)
    return True, device_words.done(label, res)


def device_control(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """One device, several («طفّي كل الأضواء»), or a room; `by` moves a dimmer
    relative to where it is («خفّفي الإضاءة شوي»)."""
    from app.features.device_store import list_devices

    devices, missing = _targets(args, ctx.message)
    if not devices:
        known = list_devices()
        if not known:
            return _no(lang.say("no_devices"))
        names = lang.say("sep").join(d["label"] for d in known)
        return _no(lang.say("no_such_device", names=names))
    action = str(args.get("action", "")).strip()
    later: List[str] = []
    if args.get("by") in (None, ""):
        devices, later, refused_timer = takeback.now_or_later(ctx, devices, action, args.get("value", ""))
        if refused_timer and not devices:
            return takeback.timer_refused(refused_timer)
        if not devices and not missing:
            return takeback.left_for_later()
    done, unsure, lines = 0, False, []
    for d in devices:
        value: Any = args.get("value", "")
        act = action
        if args.get("by") not in (None, ""):
            value = _relative(d, args["by"])
            act = "set"
            if value is None:
                lines.append(lang.say("device_how_much", label=d.get("label", "")))
                continue
        ok, line = _actuate_one(d, act, value)
        done += bool(ok)
        unsure = unsure or ok is None
        lines.append(line)
    lines += [lang.say("not_found_named", said=m) + "." for m in missing]
    out = {"ok": done == len(devices) and not missing, "done": done, "reply": "\n".join(lines)}
    if not out["ok"] and (done or unsure):
        out["unsure"] = True       # some of it happened, or may have: the same call is not sent again
    if later:
        # For the model alone (`takeback`): what it set for later and did not send now.
        out["left_for_later"] = later
    return out


def device_state(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """«الضو شغّال؟»: each device's last state, whether it is connected, when last heard."""
    from app.features.device_store import get_device, list_devices

    if args.get("device") or args.get("room") or args.get("devices"):
        devices, missing = _targets(args, ctx.message)
        if not devices:
            return _no(lang.say("not_found_named", said=lang.say("sep").join(missing)) + ".")
    else:
        devices = [get_device(d["name"]) for d in list_devices()]
    rows = [{"device": d.get("label") or d.get("name"), "name": d.get("name"),
             "room": d.get("room") or "", "state": device_words.state(d.get("state")) or "غير معروف",
             "connected": bool(d.get("online")),
             "last_seen": W.local_text(d["last_seen"]) if d.get("last_seen") else ""}
            for d in devices if d]
    return {"ok": True, "devices": rows,
            "note": "state هي آخر حالة انبعتت للجهاز؛ connected إذا هو متّصل هلأ."}


def _scenes_off(ctx: TurnCtx) -> Optional[Dict[str, Any]]:
    """Scenes are off for him (`scene_store.offered`): the tool is not his, as if unknown."""
    from app.features import scene_store
    if scene_store.offered(ctx.user_id):
        return None
    return {"ok": False, "error": "scenes_off"}


def scene_apply(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    from app.features.scene_store import apply_scene, list_scenes

    off = _scenes_off(ctx)
    if off:
        return off

    # apply_scene sends each action once; it reports how many reached their device.
    r = apply_scene(str(args.get("name", "")))
    if not r.get("ok"):
        names = [s.get("label") or s["name"] for s in list_scenes()]
        return _no(lang.say("scene_unknown", names=lang.say("sep").join(names)) if names else lang.say("scene_none"))
    tail = _passed_over(r)
    if not r.get("sent"):
        return {**_no(lang.say("scene_not_sent", label=r["label"], tail=tail)),
                **({"unsure": True} if r.get("unsure") else {})}
    return {"ok": not tail, **({"unsure": True} if tail else {}), "reply": lang.say("scene_applied", label=r["label"],
                                              tail="." + tail if tail else " 🏠")}


def scene_save(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """Save a scene from talk: a new name is a new scene, a name he has replaces its actions.
    Every device must be one of his (`scene_store.unknown_devices`), so nothing is saved that
    would only be passed over later."""
    from app.features import scene_store

    off = _scenes_off(ctx)
    if off:
        return off
    label = str(args.get("name", "")).strip()
    actions = args.get("actions") if isinstance(args.get("actions"), list) else []
    actions = [a for a in actions if isinstance(a, dict)]
    if not label or not scene_store._clean_actions(actions):
        return _no(lang.say("scene_save_empty"))
    # By the name he calls it, as `device_control` takes it.
    actions = [{**a, "device": (_resolve_device(str(a.get("device") or "")) or a).get("name") or a.get("device")}
               for a in actions]
    unknown = scene_store.unknown_devices(actions)
    if unknown:
        return _no(lang.say("scene_save_unknown", names=lang.say("sep").join(unknown)))
    bad = scene_store.not_taken(actions)
    if bad:
        why = lang.say("device_not_allowed", label=bad[0], allowed=device_words.allowed(bad[1]))
        return _no(lang.say("scene_save_not_taken", why=why))
    if scene_store.get_scene(label):
        r = scene_store.set_scene_actions(label, actions)
        said = "scene_changed"
    else:
        r = scene_store.add_scene(label, label=label, actions=actions)
        said = "scene_saved"
    if not r.get("ok"):
        return _no(lang.say("scene_save_empty"))
    return {"ok": True, "name": r["name"], "reply": lang.say(said, label=label)}


def scene_delete(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    from app.features import scene_store

    off = _scenes_off(ctx)
    if off:
        return off
    label = str(args.get("name", "")).strip()
    # What it held, so «رجّعه» can save it again with `scene_save` (`undo` keeps no scenes).
    held = scene_store.get_scene(label)
    if not held or not scene_store.delete_scene(label).get("ok"):
        return _no(lang.say("scene_none", label=label))
    return {"ok": True, "deleted": True, "actions": held["actions"],
            "reply": lang.say("scene_deleted", label=label)}


def _passed_over(r: Dict[str, Any]) -> str:
    """What a scene or a restore left out, by name: the devices whose board is gone, the
    legacy words no device of his answers to, and the ones the command did not reach."""
    parts = []
    if r.get("skipped"):
        parts.append(lang.say("scene_skipped", names=lang.say("sep").join(r["skipped"])))
    if r.get("offline"):
        parts.append(lang.say("scene_offline", names=lang.say("sep").join(r["offline"])))
    if r.get("not_known"):
        parts.append(lang.say("restore_some_unknown", names=lang.say("sep").join(r["not_known"])))
    if r.get("missed"):
        parts.append(lang.say("scene_missed", names=lang.say("sep").join(r["missed"])))
    return "".join(parts)


def room_restore(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    from app.features.scene_store import restore_room

    off = _scenes_off(ctx)
    if off:
        return off

    r = restore_room()
    if not r.get("ok"):
        if r.get("not_known"):
            return _no(lang.say("restore_not_known", names=lang.say("sep").join(r["not_known"])))
        return _no(lang.say("restore_nothing"))
    tail = _passed_over(r)
    if not r.get("sent"):
        return _no(lang.say("restore_not_sent", tail=tail))
    return {"ok": not tail, "reply": lang.say("restored", tail="." + tail if tail else " 🏠")}


def web_search(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    from app.features.research import web_answer

    query = str(args.get("query") or ctx.message or "").strip()
    ran, reply = web_answer(query, ctx.message)
    return {"ok": ran, "reply": reply}


def weather(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    from app.features.weather import UnknownCity, format_weather_for_prompt, get_weather, home_city

    # Refused, not answered with today: his «tomorrow» got today's weather until 21 Dec 2026.
    day = {0: 0, 1: 1, 2: 2, "0": 0, "1": 1, "2": 2}.get(args.get("day") or 0)
    if day is None or isinstance(args.get("day"), bool):
        return _no(lang.say("weather_too_far"))
    city = str(args.get("city") or "").strip() or home_city(ctx.user_id)
    if not city:
        return _no(lang.say("weather_no_city"))
    try:
        data = get_weather(city)
    except UnknownCity:
        return _no(lang.say("weather_unknown_city", city=city))
    if not data:
        return {**_no(lang.say("weather_failed", city=city)), "passing": True}
    reply = format_weather_for_prompt(data, day)
    return {"ok": True, "reply": reply} if reply else _no(lang.say("weather_too_far"))


def _source_photo(args: Dict[str, Any], ctx: TurnCtx) -> Tuple[Optional[bytes], bool]:
    """(the photo to edit, whether one was named): his chat photo or album photo, else None."""
    from app.features import attachments, photo_album
    if args.get("attachment_id"):
        doc = attachments.get(str(args["attachment_id"]))
        ok = doc is not None and doc.get("kind") == "image" and doc.get("data")
        return (bytes(doc["data"]) if ok else None), True
    if args.get("photo_id"):
        doc = photo_album.get_photo(ctx.user_id, args["photo_id"])
        return (photo_album.photo_bytes(doc) if doc else None), True
    return None, False


def image(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    """One image a turn: each is a paid call, and the reply carries only one. With his photo
    (`attachment_id`, `photo_id`) it is edited, as the app's editor does (since 20 Dec 2026)."""
    from app.features import picture_rules, vision
    from app.integrations.azure_flux import FluxTimedOut

    if ctx.artifacts.get("image_bytes"):
        return _no(lang.say("image_one_at_a_time"))
    prompt = str(args.get("prompt") or ctx.message or "").strip()
    if picture_rules.refused(prompt, ctx.message, photo=bool(args.get("attachment_id") or args.get("photo_id"))):
        return _no(lang.say("image_refused"))
    source, named = _source_photo(args, ctx)
    if named and source is None:
        return _no(lang.say("image_no_photo"))
    try:
        if source is not None:
            image_bytes = vision.edit_image_with_azure(source, prompt) if prompt else None
        else:
            image_bytes = vision.generate_image_with_azure(prompt) if prompt else None
    except FluxTimedOut:
        image_bytes = None
    if not image_bytes:
        return _no(lang.say("image_failed"))
    ctx.artifacts["image_bytes"] = image_bytes
    ctx.artifacts["caption"] = prompt
    return {"ok": True, "reply": lang.say("image_done")}

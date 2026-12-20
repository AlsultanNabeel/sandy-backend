"""`device_manage`: rename a device or his robot, put a device in a room, delete a device, from
the chat and the call, the robot's call included (20 Dec 2026). Before, only the app's device
sheet (`PATCH`/`DELETE /api/devices/<name>`) and the robot's page (`PATCH /api/nodes/<id>`) could.

A rename or a room is changed at once (a word puts it back); a delete waits for his yes. A part
the robot declares comes back as a new device on its next heartbeat, as after the app's delete.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, needs_confirmation, refused

_S = {"type": "string"}
ACTIONS = ("rename", "room", "delete")

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "device_manage",
     "description": ("رتّبي أجهزته متل صفحة الجهاز بالتطبيق: rename «سمّي اللمبة ضو الصالون» (robot=true لاسم "
                     "الروبوت نفسه «سمّي الروبوت سندس»)، room «حطّي المروحة بغرفة النوم» (room فاضي = بلا "
                     "غرفة)، delete «امسحي جهاز الريموت» (بتستنى موافقته). مش للتشغيل والإطفاء: هداك "
                     "device_control. Rename a device or the robot, set a device's room, delete a device."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(ACTIONS)},
         "device": {**_S, "description": "الجهاز باسمه"},
         "robot": {"type": "boolean", "description": "rename للروبوت نفسه"},
         "name": {**_S, "description": "الاسم الجديد (rename)"},
         "room": {**_S, "description": "الغرفة (room)"}},
         "required": ["action"]}},
]


def _rename_robot(name: str) -> Dict[str, Any]:
    from app.features import node_store
    nodes = node_store.list_nodes()
    if not nodes:
        return refused("no_robot", reply=lang.say("robot_update_none"))
    r = node_store.rename_node(nodes[0]["node_id"], name)
    if not r.get("ok"):
        return refused(r.get("error", "not_saved"), reply=lang.say("ir_not_saved"))
    return {"ok": True, "robot": name, "reply": lang.say("device_renamed", name=name)}


def device_manage(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    from app.brain.tools_world import _resolve_device
    from app.features import device_store
    action = str(args.get("action") or "").strip()
    if action not in ACTIONS:
        return refused(f"unknown action {action!r}")
    name = " ".join(str(args.get("name") or "").split())
    if action == "rename" and not name:
        return refused("no_name", reply=lang.say("device_which_name"))
    if action == "rename" and args.get("robot") is True:
        return _rename_robot(name)
    said = str(args.get("device") or "").strip()
    d = _resolve_device(said)
    if d is None:
        known = lang.say("sep").join(x.get("label") or x["name"] for x in device_store.list_devices())
        return refused("not_found", reply=lang.say("no_such_device", names=known or "—"))
    label = d.get("label") or d["name"]
    if action == "rename":
        r = device_store.update_device(d["name"], label=name)
        reply = lang.say("device_renamed", name=name)
    elif action == "room":
        room = " ".join(str(args.get("room") or "").split())
        r = device_store.update_device(d["name"], room=room)
        reply = lang.say("device_roomed", label=label, room=room or "—")
    else:
        if not ctx.confirmed:
            return needs_confirmation(lang.say("device_held_delete", label=label))
        r = device_store.delete_device(d["name"])
        reply = lang.say("device_deleted", label=label)
    if not r.get("ok"):
        return refused(r.get("error", "not_saved"), reply=lang.say("ir_not_saved"))
    return {"ok": True, "device": d["name"], "reply": reply}


HANDLERS = {"device_manage": device_manage}

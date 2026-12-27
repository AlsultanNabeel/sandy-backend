"""`robot_update`: tell his robot's firmware and whether a newer one waits, and ask the robot to
update now, from the chat and the call, the robot's call included. Before 16 Dec 2026 only the
app's «Check for updates» and «Update now» buttons could (`features/ota_check.py`, 0.13.12).

The ask is the app's own (`ota_check.check_now`): only his own robot, one ask of each kind a
minute, nothing sent to a robot that is offline, and an empty or ``force`` payload, so nothing
she says reaches the board. The board installs only a release the update server offers it. Its status also says when a waiting update goes in by
itself (`ota_night`) and what the last one brought, until he has seen it (`robot_news`).
She asks first only by saying that it restarts: on the robot's own call the call drops then.
Behind the same ``ota_button`` switch as the buttons.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.features import ota_check, ota_night, robot_news
from app.utils import flags

ACTIONS = ("status", "update")

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "robot_update",
     "description": ("تحديث برنامج الروبوت، نفس زرّي التطبيق: status «شو نسخة الروبوت؟»، «في تحديث؟»، «شو الجديد فيك؟»؛ update "
                     "«حدّثي الروبوت». الروبوت بيرجع يشتغل بعد التحديث، فلو هو عالمكالمة معه قوليله إنها "
                     "رح تنقطع قبل ما تبعتي. weak_signal بس لو طلب يحدّث حتى لو الإشارة ضعيفة. Read his "
                     "robot's firmware and whether an update waits, or ask the robot to update now."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(ACTIONS)},
         "weak_signal": {"type": "boolean",
                         "description": "مع update: حدّث حتى لو إشارة الواي فاي ضعيفة («حدّث هلّق»)"}},
         "required": ["action"]}},
]


def offered(user_id: str) -> bool:
    return flags.on(ota_check.FLAG, user_id)


def _robot() -> Optional[Dict[str, Any]]:
    """His robot (one per account), from his own tenant only."""
    from app.features import node_store
    nodes = node_store.list_nodes()
    return nodes[0] if nodes else None


def _waiting(node: Dict[str, Any]) -> str:
    """The version the update server offers this robot now, or "" when it runs the newest
    one it may have (`firmware_store.manifest_for`, the robot's own rollout bucket)."""
    from app.features import firmware_store
    m = firmware_store.manifest_for(node["node_id"], str(node.get("firmware_version") or ""))
    return m["version"] if m else ""


def robot_update(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    action = str(args.get("action") or "").strip()
    if action not in ACTIONS:
        return refused(f"unknown action {action!r}")
    node = _robot()
    if node is None:
        return refused("no_robot", reply=lang.say("robot_update_none"))
    version = str(node.get("firmware_version") or "")
    waiting = _waiting(node)
    if action == "status":
        out = {"ok": True, "version": version, "online": bool(node.get("online")),
               "update_waiting": waiting}
        if waiting and ota_night.turned_down(ctx.user_id, node["node_id"], waiting, for_good=True):
            return {**out, "update_waiting": "", "gave_up_on": waiting,
                    "note": "it tried that version, went back to its own, and will not install it: it waits for a newer one"}
        if waiting and flags.on(ota_night.SWITCH, ctx.user_id):
            out["installs_by_itself"] = (f"{ota_night.FROM_HOUR}:00-{ota_night.TO_HOUR}:00 "
                                         "his time, when he is not using it")
        news = robot_news.current()
        if news:
            out["just_updated"] = {"version": news["version"], "whats_new": news["text"]}
        return out
    if not waiting:
        return {"ok": True, "sent": False, "up_to_date": True, "version": version}
    r = ota_check.check_now(node["node_id"], ctx.user_id, force=args.get("weak_signal") is True)
    if not r.get("ok"):
        why = r.get("error") or "not_sent"
        if why in ("offline", "already_asked", "not_sent", "turned_down", "weak_signal"):
            return refused(why, reply=lang.say(f"robot_update_{why}", version=waiting))
        return refused(why)
    return {"ok": True, "sent": True, "version": version, "to": waiting, "restarts": True}


HANDLERS = {"robot_update": robot_update}

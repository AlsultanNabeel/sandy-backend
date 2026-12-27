"""`notifications`: read or change his notification switches and quiet hours from the chat and
the call, the robot's call included. They are the app's own settings (Profile › Notifications,
`features/notify_prefs`): reminders, the daily nudges, her own alerts (proactive), her question of
the day (question; `skip_question` skips today's only), and the quiet hours in which a push
arrives silently. Before 16 Dec 2026 only that screen could read or change
them, so «شو ساعات الهدوء؟» or «سكّري تنبيهاتك» got nothing.

No question first: a switch is one word away from back on. The phone reads the server's copy
each time the app opens, so a change from talk shows on the screen from then.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.brain import lang
from app.brain.ctx import TurnCtx, refused
from app.features import notify_prefs

_B = {"type": "boolean"}
_CLOCK = {"type": "string", "description": "HH:MM بـ 24 ساعة، أو \"\" لتشيلها"}

ACTIONS = ("status", "set", "skip_question")
FIELDS = (*notify_prefs.SWITCHES, "quiet_start", "quiet_end")

SCHEMAS: List[Dict[str, Any]] = [
    {"name": "notifications",
     "description": ("إعدادات إشعاراته، نفسها اللي بالتطبيق: status «شو ساعات الهدوء؟»؛ set «حطّي ساعات الهدوء "
                     "من 11 بالليل لـ 7»، «شيلي ساعات الهدوء»، «سكّري تنبيهاتك». reminders التذكيرات، daily "
                     "تذكير اليوم والملخّص، proactive تنبيهاتها هي، question سؤال اليوم «لا تسأليني كل يوم» false؛ "
                     "skip_question «تخطّي سؤال اليوم» لليوم بس. غيّري فوراً بلا سؤال، وابعتي بس اللي طلبه. "
                     "Read or change his notification switches, her question of the day and quiet hours."),
     "parameters": {"type": "object", "properties": {
         "action": {"type": "string", "enum": list(ACTIONS)},
         "reminders": {**_B, "description": "إشعارات التذكيرات"},
         "daily": {**_B, "description": "تذكير اليوم والملخّص"},
         "proactive": {**_B, "description": "تنبيهات ساندي من حالها"},
         "question": {**_B, "description": "سؤال اليوم من ساندي"},
         "quiet_start": {**_CLOCK, "description": "بداية ساعات الهدوء، HH:MM أو \"\" لتشيلها"},
         "quiet_end": {**_CLOCK, "description": "نهاية ساعات الهدوء، HH:MM أو \"\" لتشيلها"}},
         "required": ["action"]}},
]


def notifications(args: Dict[str, Any], ctx: TurnCtx) -> Dict[str, Any]:
    action = str(args.get("action") or "").strip()
    if action == "status":
        return {"ok": True, **notify_prefs.get(ctx.user_id)}
    if action == "skip_question":
        from app.api.daily_nudge_api import skip_today  # the API layer imports the brain
        from app.db import get_db
        if not skip_today(get_db(), ctx.user_id):
            return refused("no_question_today", reply=lang.say("nudge_no_question"))
        return {"ok": True, "skipped": True}
    if action != "set":
        return refused(f"unknown action {action!r}")
    try:
        changes = notify_prefs.clean({k: args[k] for k in FIELDS if k in args}, ctx.user_id)
    except ValueError as exc:
        return refused("bad_clock" if str(exc) == "time_format" else str(exc), reply=lang.say(str(exc)))
    if not changes:
        return refused("nothing_to_change", reply=lang.say("notify_nothing"))
    return {"ok": True, "changed": sorted(changes), **notify_prefs.save(ctx.user_id, changes)}


HANDLERS = {"notifications": notifications}

"""Every contract between the server, the app and the robot, in one place.

`ROUTES` is every HTTP route the server registers, with its methods and who calls it;
`SOCKETS` the sockets and the frames each side sends; `VERSIONED` what carries a
version on the wire. `tests/contracts/test_surface.py` holds the server's real routes to it
both ways, so a route nobody listed, or a listed one that went, fails and is named.

Who calls a route:
  APP        the iPhone app (its widget and share extension too), the owner's screens in it
  ROBOT      the robot's brain board
  DRIVER     the browser's own machine, let in by a ticket the server gave it (§2.4g of the map)
  PUBLISHER  `scripts/publish_firmware.py` and `scripts/provision_brain.py`, run by the owner
  WEBHOOK    RevenueCat
  MAIL       a link in an email Sandy sent, opened in a browser
  SERVICE    an outside service he connects, or his browser on its way back from one
  OPS        a health probe (the uptime workflow asks /health) or the owner by hand, never a
             client that has a version
"""
from __future__ import annotations

APP = ("app",)
ROBOT = ("robot",)
APP_AND_ROBOT = ("app", "robot")
DRIVER = ("driver",)
PUBLISHER = ("publisher",)
WEBHOOK = ("webhook",)
MAIL = ("mail",)
SERVICE = ("service",)
OPS = ("ops",)

ROUTES: dict[str, tuple[set[str], tuple[str, ...]]] = {
    # (outside /api)
    "/": ({"GET"}, OPS),
    # account
    "/api/account": ({"DELETE", "GET"}, APP),
    "/api/account/password": ({"POST"}, APP),
    "/api/account/reset": ({"POST"}, APP),
    "/api/account/sign-out-others": ({"POST"}, APP),
    # agent
    "/api/agent": ({"POST"}, APP),
    "/api/agent/stream": ({"POST"}, APP),
    # analyze-image
    "/api/analyze-image": ({"POST"}, APP),
    # attachments
    "/api/attachments": ({"POST"}, APP),
    "/api/attachments/<attachment_id>/file": ({"GET"}, APP),
    # auth
    "/api/auth/apple": ({"POST"}, APP),
    "/api/auth/email/code": ({"POST"}, APP),
    "/api/auth/email/confirm": ({"POST"}, APP),
    "/api/auth/email/login": ({"POST"}, APP),
    "/api/auth/google": ({"POST"}, APP),
    # boards
    "/api/boards": ({"GET"}, APP),
    "/api/boards/<board_id>": ({"DELETE", "GET", "PATCH"}, APP),
    "/api/boards/<board_id>/press": ({"POST"}, APP),
    "/api/boards/<board_id>/press/<press_id>/<answer>": ({"POST"}, APP),
    "/api/boards/<board_id>/restore": ({"POST"}, APP),
    "/api/boards/<board_id>/undelete": ({"POST"}, APP),
    "/api/boards/deleted": ({"GET"}, APP),
    "/api/boards/<board_id>/versions": ({"GET"}, APP),
    "/api/boards/<board_id>/versions/<int:n>": ({"GET"}, APP),
    # browser
    "/api/browser/jobs": ({"GET"}, APP),
    "/api/browser/jobs/<job_id>": ({"GET"}, APP),
    "/api/browser/jobs/<job_id>/giveback": ({"POST"}, APP),
    "/api/browser/jobs/<job_id>/live": ({"GET"}, APP),
    "/api/browser/jobs/<job_id>/shot": ({"GET"}, APP),
    "/api/browser/jobs/<job_id>/takeover": ({"POST"}, APP),
    "/api/browser/sites": ({"GET"}, APP),
    "/api/browser/sites/<path:site>": ({"PATCH"}, APP),
    "/api/browser/sites/<site>/hosts/<host>": ({"DELETE"}, APP),
    "/api/browser/sites/<site>/session": ({"DELETE", "POST"}, APP),
    # budget
    "/api/budget": ({"POST"}, APP),
    # consent
    "/api/consent": ({"POST"}, APP),
    # currency
    "/api/currency": ({"POST"}, APP),
    # conversations
    "/api/conversations": ({"GET"}, APP),
    "/api/conversations/<cid>": ({"DELETE", "GET", "PATCH"}, APP),
    "/api/conversations/<cid>/messages": ({"POST"}, APP),
    "/api/conversations/<cid>/rewind": ({"POST"}, APP),
    "/api/conversations/<cid>/stop": ({"POST"}, APP),
    "/api/conversations/search": ({"GET"}, APP),
    # daily-nudge
    "/api/daily-nudge": ({"GET"}, APP),
    "/api/daily-nudge/answer": ({"POST"}, APP),
    "/api/daily-nudge/skip": ({"POST"}, APP),
    # devices
    "/api/devices": ({"GET", "POST"}, APP),
    "/api/devices/<name>": ({"DELETE", "PATCH"}, APP),
    "/api/devices/<name>/control": ({"POST"}, APP),
    "/api/devices/<name>/image": ({"POST"}, APP),
    "/api/devices/<name>/ir-learn": ({"POST"}, APP),
    "/api/devices/<node_id>/rekey": ({"POST"}, APP),
    # diagnose
    "/api/diagnose": ({"GET"}, APP),
    # entries
    "/api/entries": ({"GET", "POST"}, APP),
    "/api/entries/<entry_id>": ({"DELETE", "PATCH"}, APP),
    # features
    "/api/features": ({"GET"}, APP),
    # feedback
    "/api/feedback": ({"POST"}, APP),
    # firmware
    "/api/firmware/board-key": ({"POST"}, PUBLISHER),
    "/api/firmware/image/<version>": ({"GET"}, ROBOT),
    "/api/firmware/manifest": ({"GET"}, ROBOT),
    "/api/firmware/publish": ({"POST"}, PUBLISHER),
    "/api/firmware/rollout": ({"POST"}, PUBLISHER),
    # hub
    "/api/hub": ({"GET"}, APP),
    "/api/hub/answer": ({"POST"}, APP),
    # idle
    "/api/idle": ({"GET", "PATCH"}, APP),
    "/api/idle/birthday": ({"DELETE", "PUT"}, APP),
    "/api/idle/coming": ({"POST"}, APP),
    "/api/idle/play": ({"POST"}, APP),
    "/api/idle/try": ({"POST"}, APP),
    # image
    "/api/image": ({"POST"}, APP),
    "/api/image/edit": ({"POST"}, APP),
    # items
    "/api/items": ({"GET", "POST"}, APP),
    "/api/items/<item_id>": ({"DELETE", "PATCH"}, APP),
    "/api/items/hide-done": ({"POST"}, APP),
    "/api/items/lists": ({"GET"}, APP),
    # jobs
    "/api/jobs": ({"GET"}, APP),
    "/api/jobs/<job_id>": ({"GET"}, APP),
    "/api/jobs/<job_id>/seen": ({"POST"}, APP),
    "/api/jobs/<job_id>/stop": ({"POST"}, APP),
    # kinds
    "/api/kinds": ({"GET"}, APP),
    # layout
    "/api/layout": ({"GET", "PUT"}, APP),
    # life
    "/api/life/focus": ({"GET"}, APP),
    "/api/life/focus/history": ({"GET"}, APP),
    "/api/life/focus/start": ({"POST"}, APP),
    "/api/life/focus/stop": ({"POST"}, APP),
    "/api/life/scenes": ({"GET", "POST"}, APP),
    "/api/life/scenes/actions": ({"POST"}, APP),
    "/api/life/scenes/apply": ({"POST"}, APP),
    "/api/life/scenes/delete": ({"POST"}, APP),
    # listen
    "/api/listen": ({"GET"}, APP),
    "/api/listen/<listen_id>": ({"GET"}, APP),
    "/api/listen/<listen_id>/discard": ({"POST"}, APP),
    "/api/listen/<listen_id>/save": ({"POST"}, APP),
    "/api/listen/<listen_id>/tasks": ({"POST"}, APP),
    # nodes
    "/api/nodes": ({"GET"}, APP),
    "/api/nodes/<node_id>": ({"DELETE", "PATCH"}, APP),
    "/api/nodes/<node_id>/ir/last": ({"GET"}, APP),
    "/api/nodes/<node_id>/ir/learn": ({"POST"}, APP),
    "/api/nodes/<node_id>/ota": ({"POST"}, APP),
    "/api/nodes/<node_id>/wifi": ({"POST"}, APP),
    "/api/nodes/pair": ({"POST"}, APP),
    "/api/nodes/pair/confirm": ({"POST"}, APP),
    # connections
    "/api/connections": ({"GET"}, APP),
    "/api/connections/<key>": ({"DELETE"}, APP),
    "/api/connections/callback": ({"GET"}, SERVICE),
    "/api/connections/client.json": ({"GET"}, SERVICE),
    "/api/connections/dismiss": ({"POST"}, APP),
    "/api/connections/finish": ({"POST"}, APP),
    "/api/connections/start": ({"POST"}, APP),
    # notification-settings
    "/api/notification-settings": ({"GET", "POST"}, APP),
    # notify
    "/api/notify/email": ({"DELETE", "GET", "POST"}, APP),
    "/api/notify/email/confirm": ({"GET", "POST"}, MAIL),
    "/api/notify/suggestions/open": ({"GET"}, MAIL),
    "/api/notify/task/open": ({"GET"}, MAIL),
    "/api/notify/task/stop": ({"GET", "POST"}, MAIL),
    # onboarding
    "/api/onboarding": ({"GET", "POST"}, APP),
    # owner
    "/api/owner/costs": ({"GET"}, APP),
    "/api/owner/allowances": ({"GET", "POST"}, APP),
    "/api/owner/monitor": ({"GET"}, OPS),   # the owner reads it by hand, with his token
    "/api/owner/radio/check": ({"POST"}, APP),
    "/api/owner/radio/health": ({"GET"}, APP),
    "/api/owner/radio/kill": ({"POST"}, APP),
    "/api/owner/traces": ({"GET"}, APP),
    "/api/owner/traces/<trace_id>": ({"GET"}, APP),
    # people
    "/api/people": ({"GET", "POST"}, APP),
    "/api/people/<person_id>": ({"DELETE", "GET", "PATCH"}, APP),
    # persona
    "/api/persona": ({"GET", "POST"}, APP),
    # photos
    "/api/photos": ({"GET", "POST"}, APP),
    "/api/photos/<photo_id>": ({"DELETE", "PATCH"}, APP),
    "/api/photos/<photo_id>/file": ({"GET"}, APP),
    "/api/photos/albums": ({"GET"}, APP),
    "/api/photos/groups": ({"GET", "POST"}, APP),
    "/api/photos/groups/<group_id>": ({"DELETE", "PATCH"}, APP),
    # push
    "/api/push/register": ({"POST"}, APP),
    "/api/push/unregister": ({"POST"}, APP),
    # radio
    "/api/radio": ({"POST"}, APP),
    "/api/radio/event": ({"POST"}, APP),
    "/api/radio/now": ({"GET"}, APP),
    # robot-voice
    "/api/robot-voice": ({"GET", "POST"}, APP),
    # robot
    "/api/robot/events": ({"GET"}, APP),
    "/api/robot/news/seen": ({"POST"}, APP),
    # rules
    "/api/rules": ({"GET", "POST"}, APP),
    "/api/rules/<rule_id>": ({"DELETE", "PATCH"}, APP),
    # scheduled-tasks
    "/api/scheduled-tasks": ({"GET"}, APP),
    "/api/scheduled-tasks/<task_id>": ({"DELETE", "PATCH"}, APP),
    "/api/scheduled-tasks/<task_id>/pause": ({"POST"}, APP),
    "/api/scheduled-tasks/<task_id>/preview": ({"POST"}, APP),
    "/api/scheduled-tasks/<task_id>/results": ({"GET"}, APP),
    "/api/scheduled-tasks/<task_id>/resume": ({"POST"}, APP),
    "/api/scheduled-tasks/<task_id>/seen": ({"POST"}, APP),
    # schedules
    "/api/schedules": ({"GET", "POST"}, APP),
    "/api/schedules/<schedule_id>": ({"DELETE", "PATCH"}, APP),
    "/api/schedules/<schedule_id>/seen": ({"POST"}, APP),
    "/api/schedules/<schedule_id>/snooze": ({"POST"}, APP),
    "/api/schedules/armed": ({"POST"}, APP),
    # skills
    "/api/skills": ({"GET"}, APP),
    "/api/skills/<skill_id>": ({"DELETE", "GET"}, APP),
    "/api/skills/<skill_id>/activate": ({"POST"}, APP),
    "/api/skills/<skill_id>/pause": ({"POST"}, APP),
    "/api/skills/<skill_id>/resume": ({"POST"}, APP),
    "/api/skills/<skill_id>/rollback": ({"POST"}, APP),
    "/api/skills/<skill_id>/versions/<int:n>": ({"GET"}, APP),
    "/api/skills/settings": ({"PUT"}, APP),
    # stats
    "/api/stats": ({"GET"}, APP),
    # stop
    "/api/stop": ({"DELETE", "GET", "POST"}, APP),
    # subscription
    "/api/subscription": ({"GET"}, APP),
    # suggestions
    "/api/suggestions": ({"GET"}, APP),
    "/api/suggestions/<suggestion_id>/accept": ({"POST"}, APP),
    "/api/suggestions/<suggestion_id>/refuse": ({"POST"}, APP),
    "/api/suggestions/weekly": ({"PUT"}, APP),
    # summary
    "/api/summary": ({"POST"}, APP),
    # tables
    "/api/tables": ({"GET", "POST"}, APP),
    "/api/tables/<table_id>": ({"DELETE", "GET", "PATCH"}, APP),
    "/api/tables/<table_id>/export": ({"GET"}, APP),
    "/api/tables/<table_id>/query": ({"POST"}, APP),
    "/api/tables/<table_id>/restore": ({"POST"}, APP),
    "/api/tables/<table_id>/rows": ({"GET", "POST"}, APP),
    "/api/tables/<table_id>/rows/<row_id>": ({"DELETE", "PATCH"}, APP),
    "/api/tables/<table_id>/undelete": ({"POST"}, APP),
    "/api/tables/deleted": ({"GET"}, APP),
    "/api/tables/<table_id>/versions": ({"GET"}, APP),
    # undo
    "/api/undo": ({"POST"}, APP),
    # voice
    # usage
    "/api/usage": ({"GET"}, APP),
    "/api/voice/enroll": ({"GET", "POST"}, APP),
    "/api/voice/tts": ({"POST"}, APP),
    # weather
    "/api/weather": ({"GET"}, APP),
    # (outside /api)
    "/driver": ({"GET"}, DRIVER),
    "/driver/page": ({"GET"}, DRIVER),
    "/health": ({"GET"}, OPS),
    "/robot": ({"GET"}, ROBOT),
    "/static/<path:filename>": ({"GET"}, OPS),
    "/voice": ({"GET"}, APP_AND_ROBOT),
    "/voice/enroll": ({"GET"}, APP),
    "/webhook/revenuecat": ({"POST"}, WEBHOOK),
}

# Routes that went with a feature; none may come back under the same name.
GONE = (
    "/api/tasks", "/api/reminders", "/api/life/habits", "/api/life/expenses",
    "/api/life/journal", "/api/life/shopping", "/api/life/books", "/api/goals",
    "/api/future-messages", "/api/gifts", "/api/insights/weekly", "/api/timeline",
    "/api/share/saved", "/api/plans", "/api/memory", "/api/guest-usage/status",
    "/api/chat/history",
    # Sign-up opened an account before its address was confirmed (25 Dec 2026: `code`, `confirm`).
    "/api/auth/email/register",
    # The camera and the room board (removed 14 Oct 2026).
    "/api/cam/upload", "/api/nodes/<node_id>/snapshot", "/api/nodes/<node_id>/snapshot/<req_id>",
    "/api/nodes/<node_id>/room/light-arm",
)

# The sockets: the frames each side sends, by their `type` (§3.1, §4.5 of the map; the driver's, §2.4g).
SOCKETS = {
    "/voice": {
        "users": APP_AND_ROBOT,
        "app_hello": ("type", "token"),
        "robot_hello": ("type", "device_id", "ts", "hmac", "kv", "caps", "mode"),
        "to_server": ("hello", "listen_end", "barge_in", "<audio>"),
        "to_client": ("auth_ok", "error", "ended", "end_turn", "interrupted", "working", "mode",
                      "mood", "listen_cue", "radio", "radio_end", "robot_voice", "ping", "<audio>"),
    },
    "/voice/enroll": {"users": APP, "app_hello": ("type", "token")},
    "/robot": {
        "users": ROBOT,
        "robot_hello": ("type", "device_id", "ts", "hmac", "kv"),
        "to_server": ("hello", "info", "beat", "ack", "event", "ir"),
        "to_client": ("auth_ok", "error", "cmd", "renew", "restart", "beat"),
    },
    "/driver": {
        "users": DRIVER,
        "to_server": ("hello", "act", "told", "stops", "step", "ask", "ran", "failed"),
        "to_client": ("run", "answer", "stop", "end"),
    },
    "/driver/page": {"users": DRIVER, "to_client": ("<the page's DevTools messages>",)},
}

# What carries a version on the wire today, and where the server reads it.
VERSIONED = {
    "robot: control link `info`": "`firmware_version`, read by `control_ws._info`",
    "robot: OTA manifest": "`GET /api/firmware/manifest?v=`, read by `firmware_store.manifest_for`",
    "app": "nothing yet",
    "the rule": "`app/api/compat.py`: the current app and robot and the one before each",
}

"""Every action the app can take, and how she does the same from the chat and the call (20 Dec 2026).

His rule: every feature, however small, is his from the app, the chat, a call and the robot. The
robot has no buttons, so the robot's way in is its call, which has the same tools as the app's
call (`voice.declarations`), and its screen shows what she is busy with (`robot_busy`). Until 20
Dec 2026 the inventory was kept by feature, by hand (a feature counted once its main action was
in the chat), and teaching a remote's button stayed in the app alone for weeks.

So the inventory is kept here, one line for each of the server's routes, by action:

  TOOL      the brain tools that do it from talk (offered in the chat and on every call)
  STATE     she reads it without a tool: it is in what she is given each turn («وضعه هلأ»,
            the held question) or the conversation itself
  APP_ONLY  why talk does not do it, on purpose: it needs the phone (a camera, a screen, a typed
            secret), it cannot be undone and a misheard word must not do it, it is a safety
            line kept on his own signed-in screen, or it is not his action at all (a board, a
            mail link, the owner's tools, the app's own plumbing)

`tests/test_every_app_action_has_a_surface.py` fails when a route has no line here, when a line
names a route that is gone, and when a named tool is missing or not offered both in the chat and
on the call. `scripts/feature_surfaces.py` writes the readable table from this file.
"""
from __future__ import annotations

from typing import Dict, Tuple, Union

TOOL, STATE, APP_ONLY = "tool", "state", "app_only"

Entry = Tuple[str, Union[Tuple[str, ...], str]]


def t(*names: str) -> Entry:
    return TOOL, tuple(names)


def s(why: str) -> Entry:
    return STATE, why


def a(why: str) -> Entry:
    return APP_ONLY, why


_PLUMBING = "the app's own plumbing, not an action of his"
_OWNER = "the owner's operations tools, not a user's action"
_BOARD = "called by the robot itself, not by him"
_DRIVER = "called by the browser's own machine, not by him"
_SERVICE = "called on the way back from an outside service's sign-in, not by him"
_MAIL = "a page a mail link opens; talk does the same through the tool named in its line"
_SIGN_IN = "signing in or up happens on the phone before there is anyone to talk to"
_CHAT = "the chat itself: what he types is the request"
_NO_UNDO = "cannot be undone, so a misheard word on a call must never do it; kept on his screen"

ACTIONS: Dict[str, Entry] = {
    # ── the app's frame ───────────────────────────────────────────────────────────
    "GET /": a(_PLUMBING),
    "GET /health": a(_PLUMBING),
    "GET /static/<path:filename>": a(_PLUMBING),
    "GET /api/features": a(_PLUMBING),
    "GET /api/kinds": a("the log form's list of kinds; talk names the kind in `remember`"),
    "GET /api/onboarding": a("the first-run questions on the phone"),
    "POST /api/onboarding": a("the first-run questions on the phone"),
    "POST /api/consent": a("his yes to what goes to the AI services comes before there is a "
                           "Sandy to talk to, read on the phone with what it names"),
    "POST /api/push/register": a(_PLUMBING),
    "POST /api/push/unregister": a(_PLUMBING),
    "POST /api/attachments": a("a file picked on the phone; once sent, every tool reads it by id"),
    "GET /api/attachments/<attachment_id>/file": a(_PLUMBING),
    "POST /api/feedback": a("a note to the app's makers, typed on the phone"),
    "GET /api/subscription": a("the store's purchase screen"),
    "POST /webhook/revenuecat": a("the store's server, not him"),
    "POST /api/auth/apple": a(_SIGN_IN),
    "POST /api/auth/google": a(_SIGN_IN),
    "POST /api/auth/email/login": a(_SIGN_IN),
    "POST /api/auth/email/code": a(_SIGN_IN),
    "POST /api/auth/email/confirm": a(_SIGN_IN),
    "GET /api/account": a("his sign-in details on the profile screen"),
    "POST /api/account/password": a("a password is typed, never said aloud"),
    "POST /api/account/reset": a(_NO_UNDO),
    "POST /api/account/sign-out-others": a("signing his other devices out hands this phone a new key"),
    "DELETE /api/account": a(_NO_UNDO),
    # ── the chat and the call themselves ─────────────────────────────────────────
    "POST /api/agent": s(_CHAT),
    "POST /api/agent/stream": s(_CHAT),
    "GET /voice": s("the call itself (the app's and the robot's)"),
    "GET /api/robot-voice": t("settings"),
    "POST /api/robot-voice": t("settings"),
    "GET /api/conversations": a("the list of chats on the phone; inside one, its words are hers"),
    "GET /api/conversations/<cid>": a("one chat's screen; inside it, its words are hers"),
    "PATCH /api/conversations/<cid>": a("a chat's title on the phone"),
    "DELETE /api/conversations/<cid>": a("a chat removed from the phone's list"),
    "POST /api/conversations/<cid>/messages": s(_CHAT),
    "POST /api/conversations/<cid>/rewind": a("editing a message he sent, on the phone"),
    "POST /api/conversations/<cid>/stop": a("the stop button under a reply being written"),
    "GET /api/conversations/search": s("her memory of past chats is looked up for each request"),
    "POST /api/analyze-image": s("a photo he sends in the chat is seen by the chat"),
    "POST /api/image": t("image"),
    "POST /api/image/edit": t("image"),
    "POST /api/voice/tts": a(_PLUMBING),
    "GET /api/voice/enroll": a("his voice print is recorded on the phone's microphone"),
    "POST /api/voice/enroll": a("his voice print is recorded on the phone's microphone"),
    "GET /voice/enroll": a(_BOARD),
    "GET /robot": a(_BOARD),
    "GET /driver": a(_DRIVER),
    "GET /driver/page": a(_DRIVER),
    "GET /api/weather": t("weather"),
    # ── his life: log, lists, reminders ──────────────────────────────────────────
    "GET /api/entries": t("recall"),
    "POST /api/entries": t("remember"),
    "PATCH /api/entries/<entry_id>": t("log_update"),
    "DELETE /api/entries/<entry_id>": t("log_delete"),
    "GET /api/stats": t("summarize"),
    "POST /api/summary": t("summarize"),
    "POST /api/budget": t("settings"),
    "POST /api/currency": t("settings"),
    "POST /api/undo": t("undo"),
    "GET /api/items": t("recall"),
    "GET /api/items/lists": t("recall"),
    "POST /api/items": t("list_add"),
    "PATCH /api/items/<item_id>": t("list_update"),
    "DELETE /api/items/<item_id>": t("list_delete"),
    "POST /api/items/hide-done": t("list_update"),
    "GET /api/schedules": t("recall"),
    "POST /api/schedules": t("schedule"),
    "PATCH /api/schedules/<schedule_id>": t("schedule_update"),
    "DELETE /api/schedules/<schedule_id>": t("schedule_cancel"),
    "POST /api/schedules/<schedule_id>/snooze": t("schedule_update"),
    "POST /api/schedules/<schedule_id>/seen": a("the Done on a ring's banner; a ring is over by itself"),
    "POST /api/schedules/armed": a("the phone saying which alarms it holds"),
    "GET /api/daily-nudge": t("day_brief"),
    "POST /api/daily-nudge/answer": t("remember"),
    "POST /api/daily-nudge/skip": t("notifications"),
    "GET /api/hub": t("day_brief"),
    "POST /api/hub/answer": s("a held question is answered by saying yes or no to her"),
    # ── people, photos, pages, tables ────────────────────────────────────────────
    "GET /api/people": t("person_recall"),
    "POST /api/people": t("person_note"),
    "GET /api/people/<person_id>": t("person_recall"),
    "PATCH /api/people/<person_id>": t("person_note"),
    "DELETE /api/people/<person_id>": t("person_forget"),
    "GET /api/photos": t("photos_find"),
    "GET /api/photos/albums": t("photos_find"),
    "GET /api/photos/<photo_id>/file": t("photo_look"),
    "POST /api/photos": t("photo_keep"),
    "PATCH /api/photos/<photo_id>": t("photo_change"),
    "DELETE /api/photos/<photo_id>": t("photo_change"),
    "GET /api/photos/groups": t("photos_find"),
    "POST /api/photos/groups": t("photo_group_save"),
    "PATCH /api/photos/groups/<group_id>": t("photo_group_save"),
    "DELETE /api/photos/groups/<group_id>": t("photo_group_delete"),
    "GET /api/boards": t("board_list"),
    "GET /api/boards/<board_id>": t("board_list"),
    "GET /api/boards/deleted": t("board_list"),
    "POST /api/boards/<board_id>/undelete": t("board_restore"),
    "PATCH /api/boards/<board_id>": t("board_change"),
    "DELETE /api/boards/<board_id>": t("board_delete"),
    "GET /api/boards/<board_id>/versions": t("board_restore"),
    "GET /api/boards/<board_id>/versions/<int:n>": t("board_restore"),
    "POST /api/boards/<board_id>/restore": t("board_restore"),
    "POST /api/boards/<board_id>/press": t("table_rows_add", "table_rows_update"),
    "POST /api/boards/<board_id>/press/<press_id>/<answer>": s("a held question is answered by saying yes or no to her"),
    "GET /api/tables": t("table_list"),
    "POST /api/tables": t("table_create"),
    "GET /api/tables/<table_id>": t("table_list"),
    "GET /api/tables/deleted": t("table_list"),
    "POST /api/tables/<table_id>/undelete": t("table_restore"),
    "PATCH /api/tables/<table_id>": t("table_change"),
    "DELETE /api/tables/<table_id>": t("table_change"),
    "GET /api/tables/<table_id>/rows": t("table_query"),
    "POST /api/tables/<table_id>/rows": t("table_rows_add"),
    "PATCH /api/tables/<table_id>/rows/<row_id>": t("table_rows_update"),
    "DELETE /api/tables/<table_id>/rows/<row_id>": t("table_rows_delete"),
    "POST /api/tables/<table_id>/query": t("table_query"),
    "GET /api/tables/<table_id>/export": t("table_export"),
    "GET /api/tables/<table_id>/versions": t("table_restore"),
    "POST /api/tables/<table_id>/restore": t("table_restore"),
    # ── her own settings ─────────────────────────────────────────────────────────
    "GET /api/persona": t("settings"),
    "POST /api/persona": t("settings"),
    "GET /api/notification-settings": t("notifications"),
    "POST /api/notification-settings": t("notifications"),
    "GET /api/layout": t("screen_layout"),
    "PUT /api/layout": t("screen_layout"),
    "GET /api/rules": t("rule_list"),
    "POST /api/rules": t("rule_save"),
    "PATCH /api/rules/<rule_id>": t("rule_update"),
    "DELETE /api/rules/<rule_id>": t("rule_delete"),
    "GET /api/suggestions": s("an offer reaches him as her held question"),
    "POST /api/suggestions/<suggestion_id>/accept": s("an offer is taken by saying yes to her question"),
    "POST /api/suggestions/<suggestion_id>/refuse": s("an offer is let go by saying no to her question"),
    "PUT /api/suggestions/weekly": t("weekly_summary_set"),
    "GET /api/skills": t("skill_list"),
    "GET /api/skills/<skill_id>": t("skill_open"),
    "GET /api/skills/<skill_id>/versions/<int:n>": t("skill_open"),
    "POST /api/skills/<skill_id>/activate": t("skill_update"),
    "POST /api/skills/<skill_id>/pause": t("skill_update"),
    "POST /api/skills/<skill_id>/resume": t("skill_update"),
    "POST /api/skills/<skill_id>/rollback": t("skill_rollback"),
    "DELETE /api/skills/<skill_id>": t("skill_delete"),
    "PUT /api/skills/settings": a("a safety line: skills turning on by themselves is allowed only "
                                  "from his own session (`skill_store.set_auto` refuses any tool)"),
    # ── scheduled tasks, background work, the browser ────────────────────────────
    "GET /api/scheduled-tasks": t("task_list"),
    "GET /api/scheduled-tasks/<task_id>/results": t("task_list"),
    "POST /api/scheduled-tasks/<task_id>/seen": s("a result she tells him is marked seen once told"),
    "POST /api/scheduled-tasks/<task_id>/preview": a("the task editor's dry run before Save; from "
                                                     "talk a task is made at once and «تراجعي» takes it back"),
    "PATCH /api/scheduled-tasks/<task_id>": t("task_update"),
    "POST /api/scheduled-tasks/<task_id>/pause": t("task_update"),
    "POST /api/scheduled-tasks/<task_id>/resume": t("task_update"),
    "DELETE /api/scheduled-tasks/<task_id>": t("task_cancel"),
    "GET /api/notify/email": a("his results' email address is confirmed by a link mailed to it"),
    "POST /api/notify/email": a("his results' email address is confirmed by a link mailed to it"),
    "DELETE /api/notify/email": a("his results' email address is confirmed by a link mailed to it"),
    "GET /api/notify/email/confirm": a(_MAIL),
    "POST /api/notify/email/confirm": a(_MAIL),
    "GET /api/notify/task/open": a(_MAIL),
    "GET /api/notify/task/stop": a(_MAIL),
    "POST /api/notify/task/stop": t("task_update"),
    "GET /api/notify/suggestions/open": a(_MAIL),
    "GET /api/jobs": s("his background jobs are in «وضعه هلأ» each turn"),
    "GET /api/jobs/<job_id>": s("a job's result comes back into the chat that started it"),
    "POST /api/jobs/<job_id>/stop": t("job_stop"),
    "POST /api/jobs/<job_id>/seen": s("a result she tells him is marked seen once told"),
    "GET /api/stop": t("stop_everything"),
    "POST /api/stop": t("stop_everything"),
    "DELETE /api/stop": t("resume_everything"),
    "GET /api/browser/jobs": t("fill_status"),
    "GET /api/browser/jobs/<job_id>": t("fill_status"),
    "GET /api/browser/jobs/<job_id>/shot": a("a picture of the page, for the phone's screen"),
    "GET /api/browser/jobs/<job_id>/live": a("the live page, for the phone's screen"),
    "POST /api/browser/jobs/<job_id>/takeover": a("his own hands on the page, on the phone's screen"),
    "POST /api/browser/jobs/<job_id>/giveback": a("his own hands on the page, on the phone's screen"),
    "GET /api/browser/sites": t("browser_logins"),
    "PATCH /api/browser/sites/<path:site>": a("a safety line: a site's level is raised only from his "
                                              "own session (`browser_sites.set_level` refuses any tool)"),
    "POST /api/browser/sites/<site>/session": a("a sign-in made in the phone's browser, with his password"),
    "DELETE /api/browser/sites/<site>/session": t("browser_logins"),
    "DELETE /api/browser/sites/<site>/hosts/<host>": t("browser_logins"),
    "GET /api/connections": t("services"),
    "POST /api/connections/start": a("he signs in to the service with his own hands; `services` leads him there"),
    "POST /api/connections/finish": a("the end of that sign-in, handed over by the phone"),
    "POST /api/connections/dismiss": a("his no to a card in the app; in talk a no needs no tool, she offers once"),
    "DELETE /api/connections/<key>": t("services"),
    "GET /api/connections/callback": a(_SERVICE),
    "GET /api/connections/client.json": a(_SERVICE),
    # ── his home: devices, scenes, the robot ─────────────────────────────────────
    "GET /api/devices": t("device_state"),
    "POST /api/devices": a("a new device is wired and chosen in a form; a part the robot declares "
                           "appears by itself"),
    "PATCH /api/devices/<name>": t("device_manage", "ir_remote"),
    "DELETE /api/devices/<name>": t("device_manage"),
    "POST /api/devices/<name>/control": t("device_control"),
    "POST /api/devices/<name>/image": a("a picture picked on the phone for a screen"),
    "POST /api/devices/<name>/ir-learn": t("ir_remote"),
    "POST /api/devices/<node_id>/rekey": a("a safety line: re-keying his robot is done on his screen"),
    "GET /api/diagnose": a("a report for finding a fault, read by a person on a screen"),
    "GET /api/nodes": t("robot_events"),
    "PATCH /api/nodes/<node_id>": t("device_manage"),
    "DELETE /api/nodes/<node_id>": a(_NO_UNDO + " (releasing wipes the robot)"),
    "POST /api/nodes/<node_id>/ir/learn": t("ir_remote"),
    "GET /api/nodes/<node_id>/ir/last": t("ir_remote"),
    "POST /api/nodes/<node_id>/ota": t("robot_update"),
    "POST /api/nodes/<node_id>/wifi": a("a Wi-Fi password is typed, never said aloud"),
    "POST /api/nodes/pair": a("pairing types the code the robot shows, before the robot is his"),
    "POST /api/nodes/pair/confirm": a("pairing types the code the robot shows, before the robot is his"),
    "GET /api/robot/events": t("robot_events"),
    "POST /api/robot/news/seen": a("the Done on the card of what is new; her status tells the same"),
    "GET /api/life/scenes": t("scene_apply"),
    "POST /api/life/scenes": t("scene_save"),
    "POST /api/life/scenes/actions": t("scene_save"),
    "POST /api/life/scenes/apply": t("scene_apply"),
    "POST /api/life/scenes/delete": t("scene_delete"),
    "GET /api/life/focus": t("focus"),
    "GET /api/life/focus/history": t("focus"),
    "POST /api/life/focus/start": t("focus"),
    "POST /api/life/focus/stop": t("focus"),
    "GET /api/idle": t("idle_moves"),
    "PATCH /api/idle": t("idle_moves"),
    "POST /api/idle/play": t("idle_moves"),
    "POST /api/idle/try": t("idle_moves"),
    "PUT /api/idle/birthday": t("birthday_set"),
    "DELETE /api/idle/birthday": t("birthday_set"),
    "POST /api/idle/coming": t("coming_home"),
    "GET /api/radio/now": t("radio_control"),
    "POST /api/radio": t("radio_play", "radio_control"),
    "POST /api/radio/event": a(_BOARD),
    "GET /api/listen": t("listen_sessions"),
    "GET /api/listen/<listen_id>": t("listen_sessions"),
    "POST /api/listen/<listen_id>/save": t("listen_save"),
    "POST /api/listen/<listen_id>/discard": t("listen_discard"),
    "POST /api/listen/<listen_id>/tasks": t("listen_tasks_add"),
    # ── the robot's firmware and the owner ───────────────────────────────────────
    "GET /api/firmware/manifest": a(_BOARD),
    "GET /api/firmware/image/<version>": a(_BOARD),
    "POST /api/firmware/board-key": a(_OWNER),
    "POST /api/firmware/publish": a(_OWNER),
    "POST /api/firmware/rollout": a(_OWNER),
    "GET /api/owner/traces": a(_OWNER),
    "GET /api/owner/traces/<trace_id>": a(_OWNER),
    "GET /api/owner/costs": a(_OWNER),
    "GET /api/owner/monitor": a(_OWNER),
    "GET /api/owner/allowances": a(_OWNER),
    "POST /api/owner/allowances": a(_OWNER),
    "GET /api/usage": s("she is told once his month's allowance is used, and tells him near its end"),
    "GET /api/owner/radio/health": a(_OWNER),
    "POST /api/owner/radio/check": a(_OWNER),
    "POST /api/owner/radio/kill": a(_OWNER),
}

"""Every route a client still calls stays registered, with the methods it uses.

The iPhone app, the boards, the RevenueCat webhook and the firmware publish
script are the only callers; the old per-feature routes are gone (phase 5).
"""

from __future__ import annotations

import pytest

from app.api.server import create_app

KEPT = {
    "/api/account": {"GET", "DELETE"},
    "/api/account/reset": {"POST"},
    "/api/agent": {"POST"},
    "/api/agent/stream": {"POST"},
    "/api/analyze-image": {"POST"},
    "/api/auth/apple": {"POST"},
    "/api/auth/email/login": {"POST"},
    "/api/auth/email/register": {"POST"},
    "/api/auth/google": {"POST"},
    "/api/conversations": {"GET"},
    "/api/conversations/<cid>": {"GET", "PATCH", "DELETE"},
    "/api/conversations/<cid>/messages": {"POST"},
    "/api/conversations/search": {"GET"},
    "/api/daily-nudge": {"GET"},
    "/api/daily-nudge/answer": {"POST"},
    "/api/devices": {"GET", "POST"},
    "/api/devices/<name>": {"PATCH", "DELETE"},
    "/api/devices/<name>/control": {"POST"},
    "/api/devices/<name>/image": {"POST"},
    "/api/devices/<name>/ir-learn": {"POST"},
    "/api/entries": {"GET", "POST"},
    "/api/entries/<entry_id>": {"PATCH", "DELETE"},
    "/api/items": {"GET", "POST"},
    "/api/items/lists": {"GET"},
    "/api/layout": {"GET", "PUT", "DELETE"},
    "/api/layout/history/<step>": {"POST"},
    "/api/items/<item_id>": {"PATCH", "DELETE"},
    "/api/undo": {"POST"},
    "/api/schedules": {"GET", "POST"},
    "/api/schedules/<schedule_id>": {"PATCH", "DELETE"},
    "/api/schedules/<schedule_id>/snooze": {"POST"},
    "/api/schedules/<schedule_id>/seen": {"POST"},
    "/api/schedules/armed": {"POST"},
    "/api/kinds": {"GET"},
    "/api/summary": {"POST"},
    "/api/features": {"GET"},
    "/api/owner/traces": {"GET"},
    "/api/owner/traces/<trace_id>": {"GET"},
    "/api/owner/costs": {"GET"},
    "/api/owner/radio/health": {"GET"},
    "/api/owner/radio/check": {"POST"},
    "/api/owner/radio/kill": {"POST"},
    "/api/radio": {"POST"},
    "/api/radio/now": {"GET"},
    "/api/radio/event": {"POST"},
    "/api/idle": {"GET", "PATCH"},
    "/api/idle/play": {"POST"},
    "/api/idle/try": {"POST"},
    "/api/idle/birthday": {"PUT", "DELETE"},
    "/api/idle/coming": {"POST"},
    "/api/listen": {"GET"},
    "/api/listen/<listen_id>": {"GET"},
    "/api/listen/<listen_id>/save": {"POST"},
    "/api/listen/<listen_id>/discard": {"POST"},
    "/api/listen/<listen_id>/tasks": {"POST"},
    "/api/image": {"POST"},
    "/api/image/edit": {"POST"},
    "/api/life/focus": {"GET"},
    "/api/life/focus/history": {"GET"},
    "/api/life/focus/start": {"POST"},
    "/api/life/focus/stop": {"POST"},
    "/api/life/scenes": {"GET", "POST"},
    "/api/life/scenes/actions": {"POST"},
    "/api/life/scenes/apply": {"POST"},
    "/api/life/scenes/delete": {"POST"},
    "/api/nodes": {"GET"},
    "/api/nodes/<node_id>": {"PATCH", "DELETE"},
    "/api/nodes/<node_id>/ir/last": {"GET"},
    "/api/nodes/<node_id>/ir/learn": {"POST"},
    "/api/nodes/<node_id>/wifi": {"POST"},
    "/api/nodes/pair": {"POST"},
    "/api/nodes/pair/confirm": {"POST"},
    "/api/onboarding": {"GET", "POST"},
    "/api/persona": {"GET", "POST"},
    "/api/photos": {"GET", "POST"},
    "/api/photos/<photo_id>": {"DELETE"},
    "/api/photos/<photo_id>/file": {"GET"},
    "/api/photos/albums": {"GET"},
    "/api/push/register": {"POST"},
    "/api/push/unregister": {"POST"},
    "/api/subscription": {"GET"},
    "/api/voice/tts": {"POST"},
    "/api/weather": {"GET"},
    # The Tasks screen and where its results are emailed (the confirm link is opened from mail).
    "/api/scheduled-tasks": {"GET"},
    "/api/scheduled-tasks/<task_id>": {"DELETE", "PATCH"},
    "/api/scheduled-tasks/<task_id>/preview": {"POST"},
    "/api/items/hide-done": {"POST"},
    "/api/notify/task/open": {"GET"},
    "/api/notify/task/stop": {"GET", "POST"},
    "/api/scheduled-tasks/<task_id>/results": {"GET"},
    "/api/scheduled-tasks/<task_id>/seen": {"POST"},
    "/api/scheduled-tasks/<task_id>/pause": {"POST"},
    "/api/scheduled-tasks/<task_id>/resume": {"POST"},
    "/api/notify/email": {"GET", "POST", "DELETE"},
    "/api/notify/email/confirm": {"GET", "POST"},
    # His tables (behind the `tables` switch).
    "/api/tables": {"GET", "POST"},
    "/api/tables/<table_id>": {"GET", "PATCH", "DELETE"},
    "/api/tables/<table_id>/rows": {"GET", "POST"},
    "/api/tables/<table_id>/rows/<row_id>": {"PATCH", "DELETE"},
    "/api/tables/<table_id>/query": {"POST"},
    "/api/tables/<table_id>/export": {"GET"},
    "/api/tables/<table_id>/versions": {"GET"},
    "/api/tables/<table_id>/restore": {"POST"},
    "/api/boards": {"GET"},
    "/api/boards/<board_id>": {"GET", "PATCH", "DELETE"},
    "/api/boards/<board_id>/versions": {"GET"},
    "/api/boards/<board_id>/versions/<int:n>": {"GET"},
    "/api/boards/<board_id>/restore": {"POST"},
    "/api/boards/<board_id>/press": {"POST"},
    "/api/boards/<board_id>/press/<press_id>/<answer>": {"POST"},
    # The browser's screens: the sites, «Sandy's browser» and the emergency stop.
    "/api/stop": {"GET", "POST", "DELETE"},
    "/api/browser/sites": {"GET"},
    "/api/browser/sites/<path:site>": {"PATCH"},
    "/api/browser/sites/<site>/session": {"POST", "DELETE"},
    "/api/browser/jobs": {"GET"},
    "/api/browser/jobs/<job_id>/live": {"GET"},
    "/api/browser/jobs/<job_id>/shot": {"GET"},
    "/api/browser/jobs/<job_id>/takeover": {"POST"},
    "/api/browser/jobs/<job_id>/giveback": {"POST"},
    # The robot and the firmware tooling.
    "/voice": {"GET"},
    "/api/firmware/manifest": {"GET"},
    "/api/firmware/image/<version>": {"GET"},
    "/api/firmware/publish": {"POST"},
    "/api/firmware/rollout": {"POST"},
    "/webhook/revenuecat": {"POST"},
}

GONE = (
    "/api/tasks", "/api/reminders", "/api/life/habits", "/api/life/expenses",
    "/api/life/journal", "/api/life/shopping", "/api/life/books", "/api/goals",
    "/api/future-messages", "/api/gifts", "/api/insights/weekly", "/api/timeline",
    "/api/share/saved", "/api/plans", "/api/memory", "/api/guest-usage/status",
    "/api/chat/history",
    # The camera and the room board (removed 14 Oct 2026).
    "/api/cam/upload", "/api/nodes/<node_id>/snapshot", "/api/nodes/<node_id>/snapshot/<req_id>",
    "/api/nodes/<node_id>/room/light-arm",
)


@pytest.fixture(scope="module")
def rules():
    app = create_app()
    out = {}
    for r in app.url_map.iter_rules():
        out.setdefault(r.rule, set()).update(r.methods - {"HEAD", "OPTIONS"})
    return out


@pytest.mark.parametrize("path", sorted(KEPT))
def test_a_route_a_client_calls_is_registered(rules, path):
    assert path in rules, f"{path} is gone but a client still calls it"
    assert KEPT[path] <= rules[path], f"{path} lost {KEPT[path] - rules[path]}"


@pytest.mark.parametrize("path", GONE)
def test_an_old_feature_route_is_gone(rules, path):
    assert path not in rules

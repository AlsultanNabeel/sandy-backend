"""His notification switches and quiet hours from the chat and the call (`brain/tools_notify.py`).

Until 16 Dec 2026 only the app's Profile › Notifications screen read or changed them: «شو ساعات
الهدوء؟» or «سكّري تنبيهاتك» to her got nothing. The tool writes the same settings the screen
does, so the server's pushes follow them at once and the phone shows them when the app opens.
"""
from __future__ import annotations

from datetime import datetime

import pytest
from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.brain import tools
from app.brain.ctx import TurnCtx
from app.features import notify_prefs
from app.utils.time import USER_TZ
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture()
def users(brain_db):  # noqa: F811
    brain_db["sandy_users"].insert_many([{"_id": "userA"}, {"_id": "userB"}])
    return brain_db


def _run(user=A, **args):
    with active_user_profile_context(user):
        return tools.execute("notifications", args, TurnCtx(user_id=user["chat_id"], message="x"))


def test_offered_in_the_chat_and_on_the_call():
    assert "notifications" in {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert "notifications" in {d["name"] for d in tools.declarations("u1")}


def test_status_tells_the_apps_settings(users):
    r = _run(action="status")
    assert r["ok"] and {k: r[k] for k in notify_prefs.DEFAULTS} == notify_prefs.DEFAULTS


def test_quiet_hours_set_from_talk_silence_the_servers_pushes(users):
    r = _run(action="set", quiet_start="23:00", quiet_end="07:00")
    assert r["ok"] and r["changed"] == ["quiet_end", "quiet_start"]
    night = datetime(2026, 12, 17, 2, 0, tzinfo=USER_TZ)
    assert notify_prefs.push_rule("userA", "reminder", night) == (True, True)


def test_clearing_quiet_hours_and_a_switch_off(users):
    _run(action="set", quiet_start="23:00", quiet_end="07:00")
    r = _run(action="set", quiet_start="", quiet_end="", proactive=False)
    assert r["quiet_start"] == "" and r["quiet_end"] == "" and r["proactive"] is False
    assert notify_prefs.get("userA")["reminders"] is True


def test_a_bad_clock_or_nothing_to_change_is_refused_with_her_words(users):
    r = _run(action="set", quiet_start="25:00")
    assert not r["ok"] and r["error"] == "bad_clock" and r["reply"]
    assert notify_prefs.get("userA")["quiet_start"] == ""
    r = _run(action="set")
    assert not r["ok"] and r["error"] == "nothing_to_change" and r["reply"]


def test_one_account_never_changes_anothers(users):
    _run(A, action="set", daily=False)
    assert notify_prefs.get("userB")["daily"] is True
    assert _run(B, action="status")["daily"] is True


def test_a_page_job_told_in_his_quiet_hours_makes_no_sound(users, monkeypatch):
    from app.features import browser_told, push_tokens_store
    from app.services import apns
    sent = []
    monkeypatch.setattr(apns, "is_configured", lambda: True)
    monkeypatch.setattr(push_tokens_store, "tokens_for_user", lambda uid: ["tok"])
    monkeypatch.setattr(apns, "send", lambda *a, silent=False, **k: sent.append(silent) or (True, "ok"))
    for quiet in (True, False):
        monkeypatch.setattr(notify_prefs, "quiet", lambda *_a: quiet)
        browser_told._push("userA", "أبعت النموذج؟")
    assert sent == [True, False]

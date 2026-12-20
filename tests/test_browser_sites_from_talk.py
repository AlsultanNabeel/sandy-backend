"""His browser's sites from the chat and the call (`browser_logins`): which sites, at what level,
signed in or not; sign out of one; stop trusting another host for one.

Until 20 Dec 2026 only the app's Sites screen showed them or signed out: «من وين أنا مسجّل
دخول؟» or «طلّعني من أمازون» got nothing. Only the safe direction is offered: a level is raised
only from his own session on the screen (`browser_sites.set_level` refuses any tool), and a
sign-in comes only from his phone's browser.
"""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from test_browser_sites import KEY, STATE, _hand

from app.brain import tools, voice
from app.brain.ctx import TurnCtx
from app.features import browser_sites as S
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_LTM_KEY", KEY)
    monkeypatch.setenv("SANDY_FLAGS", '{"browser": ["userA"]}')
    S.init_browser_sites(brain_db)
    with active_user_profile_context(A):
        S.set_level("app.example.com", S.FILL, hand=_hand())
        S.save_session("app.example.com", STATE)
        S.trust("app.example.com", ["pay.example.net"])
    return brain_db


def run(**args):
    with active_user_profile_context(A):
        return tools.execute("browser_logins", args, TurnCtx(user_id="userA", message="x"))


def test_offered_with_the_browsers_switch_in_the_chat_and_on_the_call(on):
    assert "browser_logins" in {s["function"]["name"] for s in tools.openai_tools("userA")}
    assert "browser_logins" in {d["name"] for d in voice.declarations(True, "userA")}
    assert "browser_logins" not in {s["function"]["name"] for s in tools.openai_tools("userZ")}


def test_list_says_what_the_sites_screen_shows(on):
    r = run(action="list")
    assert r["ok"] and r["sites"][0]["site"] == "app.example.com"
    assert r["sites"][0]["signed_in"] and r["sites"][0]["level"] == S.FILL


def test_sign_out_forgets_the_sign_in_and_keeps_the_level(on):
    assert run(action="sign_out", site="https://app.example.com/home")["ok"]
    with active_user_profile_context(A):
        assert S.session("app.example.com") is None and S.level("app.example.com") == S.FILL


def test_forget_host_stops_trusting_it(on):
    assert run(action="forget_host", site="app.example.com", host="pay.example.net")["ok"]
    with active_user_profile_context(A):
        assert S.trusted("app.example.com") == []


def test_no_level_can_be_raised_from_talk(on):
    props = next(s for s in tools.openai_tools("userA")
                 if s["function"]["name"] == "browser_logins")["function"]["parameters"]["properties"]
    assert "level" not in props
    assert set(props["action"]["enum"]) == {"list", "sign_out", "forget_host"}

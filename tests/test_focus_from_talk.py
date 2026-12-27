"""His focus session from the chat and the call (`brain/tools_focus.py`).

Until 16 Dec 2026 only the app's focus screen could start a session: she had no tool for it,
so «بدي أركّز ساعة» in the chat or to the robot did nothing, and she could not stop or tell one.
The tool is the app's own session: one per account, and never another account's.
"""
from __future__ import annotations

from brain_fakes import A, B, brain_db  # noqa: F401 (fixture)

from app.brain import tools
from app.brain.ctx import TurnCtx
from app.features import focus_store
from app.utils.user_profiles import active_user_profile_context


def _run(user, **args):
    with active_user_profile_context(user):
        return tools.execute("focus", args, TurnCtx(user_id=user["chat_id"], message="x"))


def test_offered_in_the_chat_and_on_the_call():
    assert "focus" in {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert "focus" in {d["name"] for d in tools.declarations("u1")}


def test_a_start_from_talk_is_the_apps_session(brain_db):  # noqa: F811
    r = _run(A, action="start", minutes=50, break_minutes=10, rounds=2, label="الفيزيا")
    assert r["ok"] and r["minutes"] == 50 and r["rounds"] == 2
    with active_user_profile_context(A):
        s = focus_store.focus_status()
    assert s["active"] and s["focus_min"] == 50 and s["break_min"] == 10 and s["label"] == "الفيزيا"


def test_no_minutes_is_twenty_five_and_a_float_is_read(brain_db):  # noqa: F811
    assert _run(A, action="start")["minutes"] == 25
    _run(A, action="stop")
    assert _run(A, action="start", minutes="45.0")["minutes"] == 45


def test_a_second_start_is_refused_and_says_what_runs(brain_db):  # noqa: F811
    _run(A, action="start", minutes=30)
    r = _run(A, action="start", minutes=60)
    assert not r["ok"] and r["error"] == "already_active" and r["reply"]
    assert r["focus_minutes"] == 30


def test_status_tells_what_is_left(brain_db):  # noqa: F811
    assert _run(A, action="status") == {"ok": True, "active": False}
    _run(A, action="start", minutes=20, label="قراية")
    r = _run(A, action="status")
    assert r["active"] and r["phase"] == "focus" and r["label"] == "قراية"
    assert 19 <= r["remaining_minutes"] <= 20


def test_a_stop_from_talk_cancels_it(brain_db):  # noqa: F811
    _run(A, action="start", minutes=25)
    r = _run(A, action="stop")
    assert r["ok"] and r["stopped"]
    assert brain_db["sandy_focus"].find_one({"user_id": "userA"})["state"] == "cancelled"
    nothing = _run(A, action="stop")
    assert not nothing["ok"] and nothing["error"] == "no_session" and nothing["reply"]


def test_another_account_neither_sees_nor_stops_it(brain_db):  # noqa: F811
    _run(A, action="start", minutes=25)
    assert _run(B, action="status") == {"ok": True, "active": False}
    assert not _run(B, action="stop")["ok"]
    assert _run(B, action="start", minutes=10)["ok"]
    with active_user_profile_context(A):
        assert focus_store.focus_status()["focus_min"] == 25


def test_an_unknown_action_is_a_refusal(brain_db):  # noqa: F811
    r = _run(A, action="pause")
    assert not r["ok"] and not r.get("broke")


def test_her_saying_she_started_or_cancelled_it_is_backed():
    from app.brain import honesty
    assert not honesty.unbacked("شغلت التركيز", ["focus"])
    assert not honesty.unbacked("لغيت الجلسة", ["focus"])


def test_the_chat_knows_a_session_is_on_and_only_his_own(brain_db):  # noqa: F811
    from app.brain import context_state
    with active_user_profile_context(A):
        assert "جلسة تركيز" not in context_state.state_block()
    _run(A, action="start", minutes=40, rounds=3, label="التقرير")
    with active_user_profile_context(A):
        block = context_state.state_block()
    assert "جلسة تركيز شغّالة على «التقرير»" in block and "جولة 1 من 3" in block
    with active_user_profile_context(B):
        assert "جلسة تركيز" not in context_state.state_block()

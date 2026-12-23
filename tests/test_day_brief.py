"""His day's brief on a greeting (phase nine, `features/day_brief`): read on his clock with no
model call, once a day then only what is new, his own only, and nothing of it with the switch
off. In the chat, on the call, and as the `day_brief` tool; the routine suggestion rides on it."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, call, system_of, text_reply, tools_reply  # noqa: F401

from app import notify
from app.blocks import items, schedules
from app.brain import background, context, lang, loop, tools
from app.brain.ctx import TurnCtx
from app.features import day_brief
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"brief": ["userA", "userB"]}')
    for uid in ("userA", "userB"):
        brain_db.sandy_users.insert_one({"_id": uid, "timezone": "Asia/Jerusalem"})

    def no_model(*a, **k):
        raise AssertionError("the brief calls no model")
    monkeypatch.setattr(background, "call", no_model)
    return brain_db


def _now():
    return datetime.now(timezone.utc)


def _later_today():
    """A time still in his day: half an hour on, or halfway to his midnight when that is
    sooner (CI ran this at 23:42 his time and the reminder fell on tomorrow)."""
    from app.utils.time import USER_TZ
    now = _now()
    local = now.astimezone(USER_TZ)
    midnight = datetime(local.year, local.month, local.day, tzinfo=USER_TZ) + timedelta(days=1)
    return now + min(timedelta(minutes=30), (midnight - now) / 2)


def _fill(profile=A, text="اجتماع الفريق"):
    with active_user_profile_context(profile):
        schedules.add("reminder", text, _now() + timedelta(minutes=5))
        items.add("tasks", "ادفع الفاتورة", due=_now() - timedelta(days=2))
        notify.deliver("t1", "مراقبة الأسعار", "نزل السعر لـ 40", "ar", {}, [], [], "")


def _turn(model, message, profile=A):
    with active_user_profile_context(profile):
        return loop.run_turn(message, user_id=profile["chat_id"], chat_id=profile["chat_id"],
                             source="web", complete=model)


def test_compose_reads_today_late_and_results_with_no_model(on):
    _fill()
    with active_user_profile_context(A):
        brief = day_brief.compose("userA")
    assert [r["text"] for r in brief["today"]] == ["اجتماع الفريق"]
    assert [r["text"] for r in brief["forgotten"]] == ["ادفع الفاتورة"]
    assert [r["title"] for r in brief["changed"]] == ["مراقبة الأسعار"]


def test_today_is_his_day_not_tomorrow(on):
    with active_user_profile_context(A):
        schedules.add("reminder", "بكرا", _now() + timedelta(days=1, hours=1))
        brief = day_brief.compose("userA")
    assert brief["today"] == []


def test_a_done_item_is_not_forgotten(on):
    with active_user_profile_context(A):
        row = items.add("tasks", "خلصتها", due=_now() - timedelta(days=2))
        items.update(row, done=True)
        assert day_brief.compose("userA")["forgotten"] == []


def test_nothing_is_an_empty_block(on):
    with active_user_profile_context(A):
        brief = day_brief.compose("userA")
    assert day_brief.empty(brief) and day_brief.brief_block(brief) == ""


def test_the_second_greeting_the_same_day_gets_only_what_is_new(on):
    _fill()
    with active_user_profile_context(A):
        brief = day_brief.compose("userA")
        day_brief.seen(brief)
        day_brief.told("userA")
        again = day_brief.compose("userA")
        assert again["again"] and day_brief.empty(again)
        schedules.add("reminder", "موعد جديد", _later_today())
        assert [r["text"] for r in day_brief.compose("userA")["today"]] == ["موعد جديد"]


def test_one_account_never_reads_anothers_day(on):
    _fill(A, "سر يوسف")
    with active_user_profile_context(B):
        brief = day_brief.compose("userB")
    assert "سر يوسف" not in day_brief.brief_block(brief)
    assert day_brief.empty(brief)


def test_sealed_words_go_in_opened(on, monkeypatch):
    _fill()
    with active_user_profile_context(A):
        block = day_brief.brief_block(day_brief.compose("userA"))
    assert "نزل السعر لـ 40" in block and "gAAAA" not in block


def test_greeting_puts_the_brief_in_the_prompt_and_marks_it_told(on):
    _fill()
    model = ScriptedModel(text_reply("صباح النور"))
    _turn(model, "صباح الخير")
    system = system_of(model.seen[0])
    assert "اجتماع الفريق" in system and "تلات جمل بالكتير" in system
    assert system.rstrip().endswith(context.reply_language("صباح الخير").rstrip())
    with active_user_profile_context(A):
        assert notify.unseen() == []
    assert on.sandy_users.find_one({"_id": "userA"})["brief_told"]["day"]


def test_switch_off_leaves_the_prompt_as_it_was(on, monkeypatch):
    _fill()
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    model = ScriptedModel(text_reply("صباح النور"))
    _turn(model, "صباح الخير")
    assert "تلات جمل بالكتير" not in system_of(model.seen[0])


def test_not_a_greeting_gets_no_brief(on):
    _fill()
    model = ScriptedModel(text_reply("تمام"))
    _turn(model, "ضيفي حليب")
    assert "تلات جمل بالكتير" not in system_of(model.seen[0])


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_tool_reads_the_whole_day(on, language):
    _fill()
    with active_user_profile_context(A), lang.using(language):
        day_brief.told("userA")
        out = tools.execute("day_brief", {}, TurnCtx(user_id="userA"))
    assert out["ok"] and "اجتماع الفريق" in out["day"]


def test_the_tool_is_offered_with_the_switch_only(on, monkeypatch):
    assert "day_brief" in [t["function"]["name"] for t in tools.openai_tools("userA")]
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert "day_brief" not in [t["function"]["name"] for t in tools.openai_tools("userA")]


def test_the_call_carries_the_brief_with_the_switch_only(on, monkeypatch):
    _fill()
    with active_user_profile_context(A):
        block = day_brief.call_block(day_brief.call_brief("userA"))
        assert "اجتماع الفريق" in block and "Say this only when he greets you" in block
        monkeypatch.setenv("SANDY_FLAGS", "{}")
        assert day_brief.call_block(day_brief.call_brief("userA")) == ""


def test_the_calls_greeting_marks_seen_only_what_the_call_opened_with(on):
    """A result that came after the call opened was never told: it stays unseen for the next brief."""
    from app.api.voice_ws import memory
    _fill()
    live = {}
    memory.session_context_for("userA", "التطبيق", "", history=[], live=live)
    assert [r["title"] for r in live["brief"]["changed"]] == ["مراقبة الأسعار"]
    with active_user_profile_context(A):
        notify.deliver("t2", "مراقبة الطقس", "بتشتي بكرا", "ar", {}, [], [], "")
    memory.brief_told("userA", live["brief"])
    with active_user_profile_context(A):
        assert [r["title"] for r in notify.unseen()] == ["مراقبة الطقس"]
    assert on.sandy_users.find_one({"_id": "userA"})["brief_told"]["day"]


def test_greets_in_both_languages():
    assert day_brief.greets("صباح الخير") and day_brief.greets("Good morning!")
    for said in ("مرحبا", "هلا ساندي", "أهلين", "مسا الخير", "مساء النور", "السلام عليكم", "hi", "hey, sandy", "hello!"):
        assert day_brief.greets(said), said
    for said in ("مساعدة بالواجب", "مسافر بكرا الساعة ٥ ذكرني", "هلال رمضان متى", "مساحة الغرفة كم",
                 "السلامة المرورية", "صباحية العيد", "high time", "heyday"):
        assert not day_brief.greets(said), said
    assert not day_brief.greets("شو الطقس")

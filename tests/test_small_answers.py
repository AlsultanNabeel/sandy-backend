"""What cannot be done is said for what it is: a switch, quiet hours, a focus session, a scene, a
currency, a conversation's name; and a number is said with its word as people count."""
from __future__ import annotations

import uuid

import mongomock
import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.brain import confirm, lang, loop, tools
from app.brain.ctx import TurnCtx
from app.features import device_store, notify_prefs, users_store
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def me(brain_db):  # noqa: F811
    users_store.init_users_store(brain_db)
    brain_db.sandy_users.insert_one({"_id": "userA", "currency": "JOD"})
    with active_user_profile_context(A):
        yield brain_db


def _run(name, **args):
    return tools.execute(name, args, TurnCtx(user_id="userA", message="x"))


def test_a_switch_is_on_or_off_and_nothing_else(me):
    for wrong in ("false", "maybe", [1], 0):
        assert not _run("notifications", action="set", reminders=wrong)["ok"]
    assert notify_prefs.get("userA")["reminders"] is True
    assert _run("notifications", action="set", reminders=False)["reminders"] is False


def test_quiet_hours_need_both_ends(me):
    out = _run("notifications", action="set", quiet_start="23:00")
    assert not out["ok"] and out["reply"] == lang.say("quiet_needs_both")
    assert _run("notifications", action="set", quiet_start="23:00", quiet_end="07:00")["ok"]
    assert _run("notifications", action="set", quiet_end="08:00")["quiet_start"] == "23:00"
    out = _run("notifications", action="set", quiet_start="")
    assert (out["quiet_start"], out["quiet_end"]) == ("", "")


def test_only_a_currency_there_is_is_kept_and_an_empty_one_changes_nothing(me):
    assert not _run("settings", action="set", currency="ZZZ")["ok"]
    assert not _run("settings", action="set", currency="")["ok"]
    assert _run("settings", action="set", currency="", reply_length="short")["ok"]
    assert users_store.get_currency("userA") == "JOD"
    assert _run("settings", action="set", currency="none")["ok"]
    assert me.sandy_users.find_one({"_id": "userA"})["currency"] == ""


@pytest.mark.parametrize("minutes", [0, 300, -5])
def test_a_focus_session_past_its_limits_is_refused_not_changed(me, minutes):
    out = _run("focus", action="start", minutes=minutes)
    assert not out["ok"] and out["reply"] == lang.say("focus_bad_minutes")


def test_a_button_is_known_with_its_article_and_spelled_another_way():
    remote = {"control_type": "ir", "meta": {"buttons": {"تشغيل": "A1", "صامت": "B2", "قناة": "C3"}}}
    for said, code in (("التشغيل", "A1"), ("صامت", "B2"), ("القناه", "C3")):
        assert device_store.command_payload(remote, said)["payload"] == code
    assert not device_store.command_payload(remote, "إطفاء")["ok"]


@pytest.mark.parametrize("n, said", [(1, "مهمة وحدة"), (2, "مهمتين"), (3, "٣ مهام"), (10, "١٠ مهام"), (11, "١١ مهمة"), (103, "١٠٣ مهام")])
def test_a_number_is_said_with_its_word(n, said):
    with lang.using(lang.AR):
        assert lang.counted(n, "task") == said
    with lang.using(lang.EN):
        assert lang.counted(n, "task") == ("1 task" if n == 1 else f"{n} tasks")


def test_a_question_is_in_the_language_its_action_was_asked_in():
    with lang.using(lang.AR):
        held = confirm.with_step(None, "service_act", {}, "أضيف موعد على تقويم جوجل")
    with lang.using(lang.EN):
        assert confirm.ask(held).startswith("متأكد إنك بدك أضيف موعد")


def test_no_model_at_all_says_why(me):
    out = loop.run_turn("شو رأيك بالكتب القديمة؟", user_id="userA", chat_id="userA", pending_state=None,
                        complete=lambda *a, **k: None)
    assert out["final_response"] == lang.PHRASES["no_answer_now"]["ar"]


def test_a_conversations_name_is_his(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    from app.api import conversations_api as api
    from app.features import conversation_titles
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    db = mongomock.MongoClient().db
    c, cid = create_app(mongo_db=db).test_client(), uuid.uuid4().hex

    def rename(title, uid="u1", at=cid):
        return c.patch(f"/api/conversations/{at}", json={"title": title},
                       headers={"Authorization": f"Bearer {make_token('user', user_id=uid)}"}).status_code
    api.ensure_conversation(db, "u1", cid)
    assert rename("   ") == 400 and rename("إلي", uid="u2") == 404 and rename("إلي", at=uuid.uuid4().hex) == 404
    assert rename("اسمي أنا") == 200

    class Title:
        choices = [type("C", (), {"message": type("M", (), {"content": "تعلم السباحة"})})]
    monkeypatch.setattr("app.brain.background.call", lambda *a, **k: Title)
    conversation_titles.make_title(db.conversations, cid, "u1", "بدي أتعلم أسبح", "يلا")       # came late: his name stays
    assert db.conversations.find_one({"_id": cid})["title"] == "اسمي أنا"


@pytest.mark.parametrize("rule, said", [("بلا إيموجي بالردود", "ضفت خبز"), ("ما تستعملي إيموجي", "ضفت خبز"), ("no emojis please", "ضفت خبز"),
                                        ("ردي بنقاط", "ضفت خبز ✅ ⏰")])
def test_a_rule_against_emoji_holds_for_her_own_sentences_too(me, monkeypatch, rule, said):
    from app.features import rules_store
    monkeypatch.setattr(rules_store, "offered", lambda uid: True)
    rules_store.add(rule, language="ar")
    assert rules_store.without_emoji("ضفت خبز ✅ ⏰", "userA") == said
    assert rules_store.without_emoji("• نقطة", "userA") == "• نقطة"

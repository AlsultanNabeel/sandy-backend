"""A change of her dialect holds from the next reply, both ways, wherever a model writes for him.

25 Dec 2026: set to Maghrebi in the app, she went on in Palestinian until told in the chat; set back
to Palestinian, a receipt was answered «ديال اليوم… قربات تسالي». The dialect was named once, at
the head of the prompt, before the rules and up to thirty turns of the other dialect given as her
own; and a rule kept from the chat was said to beat it.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import pytest
from accounts import agreed
from brain_fakes import A, ScriptedModel, brain_db, system_of, text_reply  # noqa: F401

from app.brain import context, prompt_rules, lang, past_turns, persona, stm
from app.features import users_store
from app.utils.user_profiles import active_user_profile_context

OLD_REPLY = "تسجّلات الفاتورة ديال البارح، والميزانية قربات تسالي"


@pytest.fixture()
def users(brain_db):  # noqa: F811
    brain_db["sandy_users"].insert_many([agreed(_id="userA"), agreed(_id="userB")])
    return brain_db


def _turns(*said, ago=timedelta(minutes=5)):
    at = (datetime.now(timezone.utc) - ago).isoformat()
    return [{"role": role, "content": words, "timestamp": at} for role, words in said]


def _asked(message, history):
    """What the model is sent for this chat message."""
    from app.brain import loop
    seen = ScriptedModel(text_reply("تمام"))
    with active_user_profile_context(A):
        loop.run_turn(message, user_id="userA", chat_id="t1", complete=seen, history=history)
    return seen.seen[0]


@pytest.mark.parametrize("old,new", [("palestinian", "maghrebi"), ("maghrebi", "palestinian"),
                                     ("egyptian", "gulf")])
def test_the_new_dialect_is_said_after_the_conversation_and_the_old_turns_are_not_hers(users, old, new):
    users_store.set_persona("userA", dialect=old)
    history = _turns(("user", "سجّلي الفاتورة"), ("assistant", OLD_REPLY))
    users["sandy_users"].update_one({"_id": "userA"}, {"$unset": {"persona.dialect_at": ""}})
    users_store.set_persona("userA", dialect=new)

    sent = _asked("شو أخبار الميزانية", history)

    assert not [m for m in sent if m["role"] == "assistant"]
    record = next(i for i, m in enumerate(sent) if OLD_REPLY in m["content"])
    assert sent[record]["role"] == "system" and "مش أسلوب" in sent[record]["content"]
    line = persona.dialect_line("userA")
    assert line in sent[-2]["content"] and record < len(sent) - 2
    assert persona.DIALECT_PRESETS[new]["words"] in line and persona.DIALECT_PRESETS[old]["words"] not in line


def test_what_was_said_since_the_change_stays_a_conversation(users):
    users_store.set_persona("userA", dialect="maghrebi")
    since = users_store.dialect_changed_at("userA")
    history = [*_turns(("user", "قبل"), ("assistant", "ردّ قبل")),
               *_turns(("user", "بعد"), ("assistant", "ردّ بعد"), ago=timedelta(minutes=-1))]
    out = past_turns.messages(history, dialect_since=since)
    assert [m["role"] for m in out] == ["system", "user", "assistant"]
    assert "ردّ قبل" in out[0]["content"] and "ردّ بعد" not in out[0]["content"]
    assert [m["role"] for m in past_turns.messages(history)] == ["user", "assistant"] * 2


def test_an_account_that_never_changed_it_keeps_its_conversation_whole(users):
    sent = _asked("كيفك", _turns(("user", "مرحبا"), ("assistant", "أهلين")))
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "system", "user"]


def test_only_another_dialect_is_a_change(users):
    """The app's screen sends the dialect with every save."""
    users_store.set_persona("userA", dialect="palestinian", reply_length="short")
    assert users_store.dialect_changed_at("userA") is None
    users_store.set_persona("userA", dialect="gulf")
    at = users_store.dialect_changed_at("userA")
    users_store.set_persona("userA", dialect="gulf", reply_length="long")
    assert at is not None and users_store.dialect_changed_at("userA") == at
    assert users_store.dialect_changed_at("userB") is None


def test_the_setting_is_newer_than_a_rule_or_a_fact_that_asked_for_another(users, monkeypatch):
    from app.features import rules_store
    monkeypatch.setattr(rules_store, "offered", lambda _uid: True)
    with active_user_profile_context(A):
        rules_store.add("احكي مغربي", language="ar")
        steady, changing = context.build_system("userA", "كيفك", [])
    assert "احكي مغربي" in steady and "مغاربية" in changing and "صارت قديمة" in changing


def test_a_dialect_he_asks_for_is_the_setting_never_a_rule():
    assert "settings مع dialect، مش rule_save" in prompt_rules.LEARNING_RULE


def test_an_english_message_is_told_nothing_of_a_dialect(users):
    with active_user_profile_context(A), lang.using(lang.EN):
        assert persona.dialect_line("userA") not in context.build_system("userA", "how are you", [])[1]


@pytest.mark.parametrize("gate_on", [True, False])
def test_the_call_says_it_after_the_recent_turns(users, gate_on):
    from app.api.voice_ws import tools
    users_store.set_persona("userA", dialect="maghrebi")
    with active_user_profile_context(A):
        body = tools._system_instruction_body("userA", gate_on)
    text = tools.with_recent_turns(body, "\nSandy: هلّق بشوف")
    assert text.index("هلّق بشوف") < text.index(persona.dialect_line("userA"))
    assert "الشامي" not in text


def test_changed_in_talk_it_holds_in_the_same_turn_and_the_same_call(users):
    from app.brain import tools
    from app.brain.ctx import TurnCtx
    with active_user_profile_context(A):
        out = tools.execute("settings", {"action": "set", "dialect": "egyptian"},
                            TurnCtx(user_id="userA", message="احكي مصري"))
    assert out["rule"] == persona.dialect_line("userA") and "مصرية" in out["rule"]


def test_a_call_text_read_before_the_change_never_stands_in_after_it(users):
    from app.api.voice_ws import tools
    began = datetime.now(timezone.utc) - timedelta(seconds=2)
    users_store.set_persona("userA", dialect="maghrebi")
    tools._shared_put("userA", 1, False, "النص القديم", began)      # written after, read before
    assert tools._shared_latest("userA", False) is None
    tools._shared_put("userA", 2, False, "النص الجديد", datetime.now(timezone.utc) + timedelta(seconds=1))
    assert tools._shared_latest("userA", False) == "النص الجديد"


def _written_by(monkeypatch, module, call):
    """The system prompt one background writer sends."""
    sent = []

    def answer(_kind, messages, **_kw):
        sent.append(messages[0]["content"])
        raise RuntimeError("no model here")
    monkeypatch.setattr("app.brain.background.call", answer)
    with active_user_profile_context(A):
        try:
            call()
        except RuntimeError:
            pass
    return sent[0]


def test_every_other_writer_is_told_it(users, monkeypatch):
    from app.api import daily_nudge_api
    from app.brain import job_runner, task_runner, tools_listen
    from app.features import browser_agent, browser_ask, vision, weekly_summary
    users_store.set_persona("userA", dialect="maghrebi")
    line, spoken = persona.dialect_line("userA"), "spoken Maghrebi Arabic"
    load = {"tasks": 1, "overdue": 0, "reminders": 0, "titles": []}
    assert line in _written_by(monkeypatch, daily_nudge_api, lambda: daily_nudge_api._generate_agenda("userA", load))
    assert line in _written_by(monkeypatch, weekly_summary, lambda: weekly_summary._written("userA", {"done": [], "late": [], "found": []}))
    assert line in vision._build_sandy_vision_system("userA")
    assert spoken in _written_by(monkeypatch, job_runner, lambda: job_runner._answer("userA", "x", "y"))
    assert spoken in _written_by(monkeypatch, tools_listen, lambda: tools_listen._ask("x", "userA"))
    assert spoken in _written_by(monkeypatch, browser_ask, lambda: browser_ask._judged("x", "userA"))
    assert spoken in _written_by(monkeypatch, task_runner, lambda: task_runner._review({}, {}, "x", "userA"))
    assert spoken in browser_agent._task({"mode": browser_agent.BROWSE, "lang": "ar", "goal": "x", "user_id": "userA"})
    with active_user_profile_context(A):
        assert spoken in task_runner._think_messages({}, {}, {})[0]["content"]


def test_a_summary_and_a_rewrite_are_told_it(users, monkeypatch):
    from app.brain import language_guard, summary, tools_recall
    users_store.set_persona("userA", dialect="gulf")
    monkeypatch.setattr(tools_recall, "summarize", lambda *_a: {
        "ok": True, "rows": [1], "count": 1, "instruction": "لخّصي", "period": "day", "from": "", "to": ""})
    sent = []
    monkeypatch.setattr("app.brain.model.complete", lambda messages, *_a, **_k: sent.append(messages))
    with active_user_profile_context(A):
        summary.summarize_text("userA", "day")
        with lang.using(lang.AR):
            language_guard.ensure("all of this is english words", lambda messages, _t: sent.append(messages))
    assert persona.dialect_line("userA") in sent[0][0]["content"]
    assert "باللهجة الخليجية" in sent[1][0]["content"]


def test_the_morning_line_is_written_again_in_the_new_dialect(users, monkeypatch):
    from app.api import daily_nudge_api
    monkeypatch.setattr(daily_nudge_api, "_is_question_day", lambda: False)
    monkeypatch.setattr(daily_nudge_api, "_generate_agenda", lambda uid, _s: persona.dialect_of(uid))
    monkeypatch.setattr(daily_nudge_api, "_load_summary", lambda _uid: {})
    with active_user_profile_context(A):
        assert daily_nudge_api.get_daily_nudge(users, "userA")["text"] == "palestinian"
        users_store.set_persona("userA", dialect="maghrebi")
        assert daily_nudge_api.get_daily_nudge(users, "userA")["text"] == "maghrebi"


def test_her_made_voice_has_the_accent_he_set(users):
    from app.integrations import gemini_tts
    users_store.set_persona("userA", dialect="egyptian")
    with active_user_profile_context(A):
        assert gemini_tts._style("happy") == "Speak natural Egyptian Arabic dialect. Happy mood."
    assert gemini_tts._style("no such mood") == "Speak natural Palestinian Arabic dialect. Neutral mood."


def test_the_turns_she_remembers_carry_the_time_the_change_is_held_against(users):
    with active_user_profile_context(A):
        stm.save("t1", "userA", "مرحبا", OLD_REPLY)
        time.sleep(0.002)       # the database keeps a time to the millisecond
        users_store.set_persona("userA", dialect="maghrebi")
        _, seen = stm.history("t1", "userA")
    [record] = past_turns.messages(seen, dialect_since=users_store.dialect_changed_at("userA"))
    assert record["role"] == "system" and OLD_REPLY in record["content"]


def test_a_refused_message_is_still_asked_again_without_the_record():
    from app.brain import refusals
    from app.brain.model import Reply
    record = past_turns.messages(_turns(("user", "كلام"), ("assistant", "ردّ")),
                                      dialect_since=datetime.now(timezone.utc))
    model = ScriptedModel(Reply(text="", refused=refusals.OTHER), text_reply("أهلين"))
    messages = [{"role": "system", "content": "a"}, *record, {"role": "system", "content": "b"},
                {"role": "user", "content": "مرحبا"}]
    assert refusals.step(model, messages, [], None, first=True).text == "أهلين"
    assert record[0] not in model.seen[1]

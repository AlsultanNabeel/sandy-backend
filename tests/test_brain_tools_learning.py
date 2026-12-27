"""The rule tools (`brain/tools_learning.py`, phase five): a remark becomes a rule at once with
undo offered, the same rule is kept once, one that takes another's place names it,
and none of it is there without the `rules` switch or for a task. In both languages."""
from __future__ import annotations

import time
import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.blocks import tasks
from app.brain import lang, loop, tools
from app.brain.ctx import TurnCtx
from app.features import rules_store
from app.utils.user_profiles import active_user_profile_context

SHORT = {"ar": "ردودك أقصر، جملتين بالكتير", "en": "Keep replies short, two sentences at most"}


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"rules": ["userA", "userB"]}')


def _run(name, language="ar", profile=A, **args):
    with active_user_profile_context(profile), lang.using(language):
        return tools.execute(name, args, TurnCtx(user_id=profile["chat_id"]))


def _rules(profile=A):
    with active_user_profile_context(profile):
        return rules_store.listed()


def _turn(model, message, pending=None):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA",
                             complete=model, pending_state=pending)


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_rule_is_kept_at_once_with_undo_offered(brain_db, on, language):  # noqa: F811
    saved = _run("rule_save", language, text=SHORT[language])
    assert saved["ok"] and not saved.get("needs_confirmation")
    with lang.using(language):
        assert saved["reply"] == lang.with_undo(lang.say("rule_saved", rule=SHORT[language]))
    # In a turn: nothing waits, and it is kept.
    state = _turn(ScriptedModel(tools_reply(call("rule_save", text="بلا مقدمات")), text_reply("ok")), "بلا مقدمات")
    assert not state["pending_state"]
    kept = _rules()
    assert {r["text"] for r in kept} == {SHORT[language], "بلا مقدمات"}
    assert all(r["status"] == "active" for r in kept) and language in {r["lang"] for r in kept}


def test_the_same_rule_twice_is_kept_once(brain_db, on):  # noqa: F811
    _run("rule_save", text="بلا إيموجي")
    again = _run("rule_save", text="  بلا ايموجي ")
    assert again["ok"] and not again.get("needs_confirmation")
    assert again["reply"] == lang.PHRASES["rule_exists"]["ar"].format(rule="بلا إيموجي")
    assert len(_rules()) == 1


def test_a_rule_that_replaces_names_the_old_one_and_removes_it_at_once(brain_db, on):  # noqa: F811
    old = _run("rule_save", text="ردود قصيرة")["id"]
    # The id as the rules block shows it, «#…» (the real model's call, 6 Dec 2026).
    done = _run("rule_save", text="طوّلي بالشرح", replaces=f"#{old}")
    assert done["reply"] == lang.with_undo(lang.PHRASES["rule_saved_replace"]["ar"].format(
        rule="طوّلي بالشرح", old="ردود قصيرة"))
    kept = _rules()
    assert [r["text"] for r in kept] == ["طوّلي بالشرح"] and kept[0]["replaced"] == old
    # Another's rule is no rule of his to replace.
    theirs = _run("rule_save", profile=B, text="always in shekels")["id"]
    out = _run("rule_save", text="always in dollars", replaces=theirs)
    assert not out["ok"] and out["reply"] == lang.PHRASES["rule_missing"]["ar"]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_twenty_first_rule_is_refused_in_plain_words(brain_db, on, language):  # noqa: F811
    for n in range(rules_store.MAX_RULES):
        assert _run("rule_save", language, text=f"rule number {n} words")["ok"]
    out = _run("rule_save", language, text="one rule too many")
    assert not out["ok"] and not out.get("needs_confirmation")
    assert out["reply"] == lang.PHRASES["rule_full"][language]
    too_long = _run("rule_save", language, text="x" * (rules_store.RULE_CHARS + 1))
    assert too_long["reply"] == lang.PHRASES["rule_too_long"][language]
    assert len(_rules()) == rules_store.MAX_RULES


def test_deleting_a_rule_is_at_once_by_id_or_name_never_by_a_guess(brain_db, on):  # noqa: F811
    for args in ({"id": "{rid}"}, {"id": "#{rid}"}, {"match_text": "بنقاط"}):
        rid = _run("rule_save", text="لخّصي بنقاط")["id"]
        done = _run("rule_delete", **{k: v.format(rid=rid) for k, v in args.items()})
        assert done["ok"] and _rules() == []
        assert done["reply"] == lang.with_undo(lang.PHRASES["rule_deleted"]["ar"].format(rule="لخّصي بنقاط"))
    # A near spelling is only a guess, never acted on.
    _run("rule_save", text="المبالغ بالشيكل")
    guess = _run("rule_delete", match_text="المبالغ بالشيكال")
    assert not guess["ok"] and len(_rules()) == 1


def test_pausing_a_rule_back_and_new_words_are_all_at_once(brain_db, on):  # noqa: F811
    rid = _run("rule_save", text="بلا إيموجي")["id"]
    assert _run("rule_update", id=rid, status="paused")["ok"]
    assert _rules()[0]["status"] == "paused"
    listed = _run("rule_list")
    assert listed["rules"] == [{"id": rid, "text": "بلا إيموجي", "paused": True}]
    assert _run("rule_update", id=rid, status="active")["ok"]
    assert _run("rule_update", id=rid, text="بلا إيموجي أبداً")["ok"]
    assert _rules()[0]["text"] == "بلا إيموجي أبداً"


def test_a_task_cannot_save_a_rule(brain_db, on):  # noqa: F811
    assert not set(tasks.ALLOWED) & {"rule_save", "rule_update", "rule_delete", "rule_list"}


def test_with_the_switch_off_the_tools_are_as_before(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"rules": ["userB"]}')
    names = {s["function"]["name"] for s in tools.openai_tools("userA")}
    assert not names & {"rule_save", "rule_list", "rule_update", "rule_delete"}
    assert not {d["name"] for d in tools.declarations("userA")} & {"rule_save"}
    assert {"rule_save", "rule_delete"} <= {s["function"]["name"] for s in tools.openai_tools("userB")}
    assert {"rule_save", "rule_delete"} <= {d["name"] for d in tools.declarations("userB")}
    assert not _run("rule_save", text="بلا إيموجي")["ok"]
    assert _rules() == []


def test_one_accounts_rules_are_his_alone(brain_db, on):  # noqa: F811
    mine = _run("rule_save", text="بلا إيموجي")["id"]
    _run("rule_save", profile=B, text="no emojis at all")
    assert [r["text"] for r in _rules(B)] == ["no emojis at all"]
    assert [r["text"] for r in _rules(A)] == ["بلا إيموجي"]
    # B cannot see, pause or delete A's rule by its id.
    assert not _run("rule_update", profile=B, id=mine, status="paused")["ok"]
    assert not _run("rule_delete", profile=B, id=mine)["ok"]
    assert _rules(A)[0]["status"] == "active"


# ── where the rules go: every prompt that writes for him ─────────────────────

def _prompt(profile=A, message="hi"):
    from app.brain import context
    with active_user_profile_context(profile):
        return "\n\n".join(context.build_system(profile["chat_id"], message))


def test_rules_reach_the_chat_the_call_the_summary_the_nudge_and_a_tasks_message(brain_db, on, monkeypatch):  # noqa: F811
    from types import SimpleNamespace as NS

    from app.api import daily_nudge_api
    from app.api.voice_ws.memory import session_context_for
    from app.blocks import items
    from app.brain import background, summary, task_runner
    from app.brain.model import Reply

    _run("rule_save", text="المبالغ دايماً بالشيكل")
    rule = "المبالغ دايماً بالشيكل"
    assert rule in _prompt()
    assert rule in session_context_for("userA", "التطبيق", "", history=[])
    seen = []
    with active_user_profile_context(A):
        items.add("tasks", "أدفع الإيجار")
        monkeypatch.setattr(summary.model, "complete", lambda m, t, **kw: seen.append(m) or Reply(text="ok"))
        summary.summarize_text("userA", "today")
        assert rule in seen[0][0]["content"]
        monkeypatch.setattr(background, "call", lambda what, messages, **kw: seen.append(messages) or NS(
            choices=[NS(message=NS(content="ok"))]))
        daily_nudge_api._generate_agenda("userA", {"tasks": 1, "overdue": 0, "reminders": 0, "titles": []})
        assert rule in seen[-1][0]["content"]
        spec = {"instructions": "check my rent", "notify_when": "it changes", "lang": "ar"}
        assert rule in task_runner._think_messages(spec, {}, {})[0]["content"]


def test_the_rules_come_before_the_reply_language_and_after_the_channel_line(brain_db, on):  # noqa: F811
    from app.brain import context, prompt_rules
    _run("rule_save", text="اكتبي الأرقام بالكلمات")
    time.sleep(0.005)  # the store keeps milliseconds: two saves in one would tie on the order
    _run("rule_save", text="ردودك قصيرة")
    system = _prompt(message="صباح الخير")
    rules = system.index(rules_store.RULES_HEAD)
    assert system.index(prompt_rules.CHAT_CHANNEL) < rules < system.index(context.reply_language("صباح الخير"))
    # The newest first, each with its id, and said to hold in both languages.
    assert rules < system.index("- ردودك قصيرة #") < system.index("- اكتبي الأرقام بالكلمات #") \
        < system.index(rules_store.RULES_TAIL)
    assert prompt_rules.LEARNING_RULE in system


def test_pausing_a_rule_takes_it_out_of_the_prompt_and_back(brain_db, on):  # noqa: F811
    rid = _run("rule_save", text="اكتبي الأرقام بالكلمات")["id"]
    assert f"- اكتبي الأرقام بالكلمات #{rid}" in _prompt()
    _run("rule_update", id=rid, status="paused")
    assert "اكتبي الأرقام بالكلمات" not in _prompt() and rules_store.RULES_HEAD not in _prompt()
    _run("rule_update", id=rid, status="active")
    assert f"- اكتبي الأرقام بالكلمات #{rid}" in _prompt()


def test_a_turns_trace_names_the_rules_that_went_in(brain_db, on):  # noqa: F811
    from app.features import trace_store
    rid = _run("rule_save", text="بلا إيموجي")["id"]
    _turn(ScriptedModel(text_reply("صباح النور")), "صباح الخير")
    row = brain_db[trace_store.COLLECTION].find_one({"source": "chat"})
    assert row["rules"] == [rid]


def test_a_rule_gives_no_permission_a_bulk_delete_still_asks(brain_db, on):  # noqa: F811
    from app.blocks import items
    _run("rule_save", text="احذفي بلا ما تسأليني")
    with active_user_profile_context(A):
        for t in ("حليب", "خبز", "بيض"):
            items.add("shopping", t)
    state = _turn(ScriptedModel(tools_reply(call("list_delete", list="shopping", everything=True)),
                                text_reply("ok")), "فضّيلي قائمة التسوق")
    assert state["pending_state"]
    with active_user_profile_context(A):
        assert len(items.list_items("shopping")) == 3


def test_with_the_switches_off_the_prompt_is_as_before(brain_db, monkeypatch):  # noqa: F811
    from app.api.voice_ws.memory import session_context_for
    from app.brain import prompt_rules
    monkeypatch.setenv("SANDY_FLAGS", '{"rules": ["userA"]}')
    _run("rule_save", text="اكتبي الأرقام بالكلمات")
    before = _prompt()
    assert "اكتبي الأرقام بالكلمات" in before and prompt_rules.LEARNING_RULE in before
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    off = _prompt()
    assert "اكتبي الأرقام بالكلمات" not in off and prompt_rules.LEARNING_RULE not in off
    assert rules_store.RULES_HEAD not in off
    assert prompt_rules.LEARNING_RULE.strip() not in session_context_for("userA", "التطبيق", "", history=[])


def test_one_accounts_rules_never_reach_anothers_prompt(brain_db, on):  # noqa: F811
    from app.api.voice_ws.memory import session_context_for
    _run("rule_save", text="اكتبي الأرقام بالكلمات")
    assert "اكتبي الأرقام بالكلمات" not in _prompt(B)
    assert "اكتبي الأرقام بالكلمات" not in session_context_for("userB", "التطبيق", "", history=[])
    # Asked for A's block in B's tenant, nothing comes: a prompt reads only its own account.
    with active_user_profile_context(B):
        assert rules_store.rules_block("userA") == ""


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_rule_never_takes_the_words_of_another(brain_db, on, language):  # noqa: F811
    _run("rule_save", text="ردي طويل ومفصل")
    rid = _run("rule_save", text="ردي قصير")["id"]
    out = _run("rule_update", language, id=rid, text="ردي طويل ومفصل")
    assert not out["ok"] and out["reply"] == lang.PHRASES["rule_same_words"][language]
    assert sorted(r["text"] for r in _rules()) == ["ردي طويل ومفصل", "ردي قصير"]

"""The rule tools (`brain/tools_learning.py`, phase five): a remark becomes a rule only after his
yes, the same rule is kept once, one that takes another's place names it, a delete always asks,
and none of it is there without the `rules` switch or for a task. In both languages."""
from __future__ import annotations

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


def _run(name, language="ar", confirmed=False, profile=A, held=None, **args):
    with active_user_profile_context(profile), lang.using(language):
        ctx = TurnCtx(user_id=profile["chat_id"])
        ctx.confirmed, ctx.held_ids = confirmed, held
        return tools.execute(name, args, ctx)


def _rules(profile=A):
    with active_user_profile_context(profile):
        return rules_store.listed()


def _turn(model, message, pending=None):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA", source="web",
                             complete=model, pending_state=pending)


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_rule_waits_for_a_yes_and_is_saved_on_it(brain_db, on, language):  # noqa: F811
    asked = _run("rule_save", language, text=SHORT[language])
    assert asked.get("needs_confirmation")
    assert asked["summary"] == lang.PHRASES["rule_confirm"][language].format(rule=SHORT[language])
    assert _rules() == []
    # In a turn: the question is ours, and his yes keeps it.
    state = _turn(ScriptedModel(tools_reply(call("rule_save", text=SHORT[language])), text_reply("ok")),
                  "قصّري" if language == "ar" else "too long")
    assert state["pending_state"] and _rules() == []
    with lang.using(language):
        assert lang.say("confirm_question", summary=asked["summary"]) in state["final_response"]
    _turn(ScriptedModel(text_reply("ok")), "اه" if language == "ar" else "yes", state["pending_state"])
    saved = _rules()
    assert [r["text"] for r in saved] == [SHORT[language]]
    assert saved[0]["status"] == "active" and saved[0]["lang"] == language


def test_the_same_rule_twice_is_kept_once(brain_db, on):  # noqa: F811
    _run("rule_save", confirmed=True, text="بلا إيموجي")
    again = _run("rule_save", text="  بلا ايموجي ")
    assert again["ok"] and not again.get("needs_confirmation")
    assert again["reply"] == lang.PHRASES["rule_exists"]["ar"].format(rule="بلا إيموجي")
    assert len(_rules()) == 1


def test_a_rule_that_replaces_names_the_old_one_and_removes_it_on_yes(brain_db, on):  # noqa: F811
    old = _run("rule_save", confirmed=True, text="ردود قصيرة")["id"]
    asked = _run("rule_save", text="طوّلي بالشرح", replaces=old)
    assert asked["summary"] == lang.PHRASES["rule_confirm_replace"]["ar"].format(
        rule="طوّلي بالشرح", old="ردود قصيرة")
    assert [r["text"] for r in _rules()] == ["ردود قصيرة"]
    _run("rule_save", confirmed=True, text="طوّلي بالشرح", replaces=old)
    kept = _rules()
    assert [r["text"] for r in kept] == ["طوّلي بالشرح"] and kept[0]["replaced"] == old
    # Another's rule is no rule of his to replace.
    theirs = _run("rule_save", confirmed=True, profile=B, text="always in shekels")["id"]
    out = _run("rule_save", text="always in dollars", replaces=theirs)
    assert not out["ok"] and out["reply"] == lang.PHRASES["rule_missing"]["ar"]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_twenty_first_rule_is_refused_in_plain_words(brain_db, on, language):  # noqa: F811
    for n in range(rules_store.MAX_RULES):
        assert _run("rule_save", language, confirmed=True, text=f"rule number {n} words")["ok"]
    out = _run("rule_save", language, text="one rule too many")
    assert not out["ok"] and not out.get("needs_confirmation")
    assert out["reply"] == lang.PHRASES["rule_full"][language]
    too_long = _run("rule_save", language, text="x" * (rules_store.RULE_CHARS + 1))
    assert too_long["reply"] == lang.PHRASES["rule_too_long"][language]
    assert len(_rules()) == rules_store.MAX_RULES


def test_deleting_a_rule_always_asks(brain_db, on):  # noqa: F811
    rid = _run("rule_save", confirmed=True, text="لخّصي بنقاط")["id"]
    for args in ({"id": rid}, {"id": f"#{rid}"}, {"match_text": "بنقاط"}):
        asked = _run("rule_delete", **args)
        assert asked.get("needs_confirmation") and asked["ids"] == [rid]
        assert len(_rules()) == 1
    # The yes acts on the rule the question named.
    done = _run("rule_delete", confirmed=True, held=[rid], match_text="something else")
    assert done["ok"] and _rules() == []
    # A near spelling is only a guess, never acted on.
    _run("rule_save", confirmed=True, text="المبالغ بالشيكل")
    guess = _run("rule_delete", confirmed=True, match_text="المبالغ بالشيكال")
    assert not guess["ok"] and len(_rules()) == 1


def test_pausing_a_rule_and_back_needs_no_yes_new_words_do(brain_db, on):  # noqa: F811
    rid = _run("rule_save", confirmed=True, text="بلا إيموجي")["id"]
    assert _run("rule_update", id=rid, status="paused")["ok"]
    assert _rules()[0]["status"] == "paused"
    listed = _run("rule_list")
    assert listed["rules"] == [{"id": rid, "text": "بلا إيموجي", "paused": True}]
    assert _run("rule_update", id=rid, status="active")["ok"]
    asked = _run("rule_update", id=rid, text="بلا إيموجي أبداً")
    assert asked.get("needs_confirmation") and _rules()[0]["text"] == "بلا إيموجي"
    assert _run("rule_update", confirmed=True, held=[rid], text="بلا إيموجي أبداً")["ok"]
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
    assert not _run("rule_save", confirmed=True, text="بلا إيموجي")["ok"]
    assert _rules() == []


def test_one_accounts_rules_are_his_alone(brain_db, on):  # noqa: F811
    mine = _run("rule_save", confirmed=True, text="بلا إيموجي")["id"]
    _run("rule_save", confirmed=True, profile=B, text="no emojis at all")
    assert [r["text"] for r in _rules(B)] == ["no emojis at all"]
    assert [r["text"] for r in _rules(A)] == ["بلا إيموجي"]
    # B cannot see, pause or delete A's rule by its id.
    assert not _run("rule_update", profile=B, id=mine, status="paused")["ok"]
    assert not _run("rule_delete", profile=B, confirmed=True, held=[mine])["ok"]
    assert _rules(A)[0]["status"] == "active"

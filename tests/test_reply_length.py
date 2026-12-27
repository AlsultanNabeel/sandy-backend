"""How long her replies are: one rule, the last word on it, in the chat and on the call.

Until 21 Dec 2026 five lines competed («جملة أو جملتين كحد أقصى» twice, «ممنوع تطويل», «جمل قصيرة»,
«ردّك قصير»), and the exception for a long answer lost to them: «who are you?» got two sentences.
"""
from __future__ import annotations

import pytest
from accounts import agreed
from brain_fakes import A, brain_db  # noqa: F401

from app import config
from app.brain import context, reply_length
from app.utils.user_profiles import active_user_profile_context

# What the replaced lines said.
OLD = ("كحد أقصى", "ممنوع تطويل", "جمل قصيرة", "ردّك قصير", "ردودك قصيرة", "استثناء مهم", "بدون شرح")


def _chat(user="userA"):
    with active_user_profile_context(A):
        return context.build_system(user, "مين إنتِ؟", [])[0]


def _call(user="userA", gate_on=False):
    from app.api.voice_ws.tools import _system_instruction_body
    with active_user_profile_context(A):
        return _system_instruction_body(user, gate_on)


PROMPTS = [lambda: _chat(), lambda: _call(), lambda: _call(gate_on=True)]


@pytest.mark.parametrize("prompt", PROMPTS)
def test_one_rule_and_none_of_the_lines_it_replaced(brain_db, prompt):  # noqa: F811
    text = prompt()
    assert text.count(reply_length.TITLE) == 1
    assert not [line for line in OLD if line in text]


def test_the_channel_line_of_a_call_and_her_default_tone_say_nothing_of_length():
    from app.api.voice_ws import memory
    assert "قصيرة، بدون" not in memory._channel_line() and "وقصير" not in config.SANDY_PERSONALITY


def test_on_the_call_it_is_the_last_word(brain_db):  # noqa: F811
    assert _call().rstrip().endswith(reply_length.rule("userA").rstrip())


@pytest.mark.parametrize("asked", ["مين إنتِ", "رؤيتك", "ميزاتك", "who are you", "your vision",
                                   "what can you do", "skill_open"])
def test_who_she_is_is_told_at_length_from_her_own_skill(asked):
    assert asked in reply_length.rule("")


def test_in_the_chat_the_answer_comes_first_and_short_and_a_call_and_his_choice_keep_theirs(users):
    # 27 Dec 2026: «كل ردودها كلام كتير مزعج للعين».
    chat, call = reply_length.rule("userA", chat=True), reply_length.rule("userA")
    assert "one to three short sentences" in chat and "one to three short sentences" not in call
    for kept in ("شو ما زبط", "التحذير", "المبلغ", "الموعد", "ناطر موافقته"):
        assert kept in chat, kept
    assert reply_length._HERSELF in chat and "وطول خطوات مهارة فتحتيها" in chat      # a skill keeps its length
    _settings(action="set", reply_length="long")
    assert reply_length.rule("userA", chat=True) == reply_length.rule("userA")


def test_a_command_stays_short():
    assert "أمر" in reply_length.rule("") and "a command" in reply_length.rule("")


def test_a_tool_that_brings_content_is_not_answered_with_a_short_confirmation(brain_db):  # noqa: F811
    """The call confirmed every tool in a few words, `skill_open` too, whose result is the answer."""
    text = _call()
    assert "بعد ما ترجع نتيجة أداة بتغيّر إشي" in text
    line = next(ln for ln in text.splitlines() if "أداة بتجيب محتوى" in ln)
    assert all(tool in line for tool in ("skill_open", "recall", "summarize", "web_search"))


@pytest.fixture()
def users(brain_db):  # noqa: F811
    brain_db["sandy_users"].insert_many([agreed(_id="userA"), agreed(_id="userB")])
    return brain_db


def _settings(**args):
    from app.brain import tools
    from app.brain.ctx import TurnCtx
    with active_user_profile_context(A):
        return tools.execute("settings", args, TurnCtx(user_id="userA", message="x"))


@pytest.mark.parametrize("length", ["short", "normal", "long"])
def test_his_choice_reaches_the_chat_and_the_call_and_nobody_elses(users, length):
    assert _settings(action="status")["reply_length"] == "auto"
    out = _settings(action="set", reply_length=length)
    # The call's prompt is fixed once it opens, so the new rule comes with the answer.
    assert out["reply_length"] == length and out["rule"] == reply_length.rule("userA", chat=True)
    assert reply_length.rule("userA") != reply_length.rule("userB")
    assert reply_length.rule("userA", chat=True) in _chat() and reply_length.rule("userA") in _call()
    assert reply_length.rule("userB") == reply_length.rule("")


def test_every_choice_keeps_a_command_short_and_only_short_shortens_her_story(users):
    for length in ("auto", "normal", "long", "short"):
        _settings(action="set", reply_length=length)
        text = reply_length.rule("userA")
        assert "a command" in text and ("طويل ومفصّل" in text) == (length != "short"), length


def test_a_length_that_is_not_one_is_refused(users):
    assert not _settings(action="set", reply_length="huge")["ok"]


def test_the_app_reads_and_sets_it(users, monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "s" * 40)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    http = create_app().test_client()
    mine = {"Authorization": f"Bearer {make_token('user', user_id='userA')}"}
    assert http.post("/api/persona", json={"reply_length": "long"}, headers=mine).status_code == 200
    assert http.get("/api/persona", headers=mine).get_json()["reply_length"] == "long"
    assert http.post("/api/persona", json={"reply_length": "huge"}, headers=mine).status_code == 400


def test_a_call_after_the_change_never_gets_the_text_built_before_it(users):
    from datetime import datetime, timedelta, timezone

    from app.api.voice_ws import tools
    from app.utils import tenant_version
    users["sandy_prompt_cache"].insert_one({
        "_id": f"userA:1:g0:r{tools._PROMPT_REV}", "user_id": "userA", "text": "old",
        "created_at": datetime.now(timezone.utc) - timedelta(minutes=1)})
    _settings(action="set", reply_length="long")
    assert tenant_version.corrected_at("userA") is not None
    assert tools._shared_latest("userA", False) is None


def test_a_long_reply_is_not_cut_by_the_token_limit():
    """700 tokens is about 400 Arabic words: a long answer stopped in the middle of a sentence."""
    from app.brain import model, responses
    assert model.MAX_TOKENS >= 1500 and responses.MAX_OUTPUT_TOKENS >= 3000

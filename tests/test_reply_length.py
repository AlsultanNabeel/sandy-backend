"""How long her replies are: one rule, the last word on it, in the chat and on the call.

Until 21 Dec 2026 five lines competed («جملة أو جملتين كحد أقصى» twice, «ممنوع تطويل», «جمل قصيرة»,
«ردّك قصير»), and the exception for a long answer lost to them: «who are you?» got two sentences.
"""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app import config
from app.brain import context, reply_length
from app.utils.user_profiles import active_user_profile_context

# What the replaced lines said.
OLD = ("كحد أقصى", "ممنوع تطويل", "جمل قصيرة", "ردّك قصير", "ردودك قصيرة", "استثناء مهم", "بدون شرح")


def _chat(user="userA", spoken=False):
    with active_user_profile_context(A):
        return context.build_system(user, "مين إنتِ؟", [], spoken=spoken)[0]


def _call(user="userA", gate_on=False):
    from app.api.voice_ws.tools import _system_instruction_body
    with active_user_profile_context(A):
        return _system_instruction_body(user, gate_on)


PROMPTS = [lambda: _chat(), lambda: _chat(spoken=True), lambda: _call(), lambda: _call(gate_on=True)]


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


def test_a_command_stays_short():
    assert "أمر" in reply_length.rule("") and "a command" in reply_length.rule("")


def test_a_tool_that_brings_content_is_not_answered_with_a_short_confirmation(brain_db):  # noqa: F811
    """The call confirmed every tool in a few words, `skill_open` too, whose result is the answer."""
    text = _call()
    assert "بعد ما ترجع نتيجة أداة بتغيّر إشي" in text
    line = next(ln for ln in text.splitlines() if "أداة بتجيب محتوى" in ln)
    assert all(tool in line for tool in ("skill_open", "recall", "summarize", "web_search"))

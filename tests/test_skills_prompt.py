"""What the model reads of his skills (`context.skills_block`, `SKILLS_RULE`): his active skills by
name and short description, the first ones with when they are used, never a draft, a paused one or
a step's words, and nothing at all without the `skills` switch."""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.brain import context, prompt_rules
from app.features import skill_store as S
from app.utils.user_profiles import active_user_profile_context

STEP = "خطوة سرية رقم"


def _skill(i, status=S.ACTIVE):
    sid = S.add({"name": f"مهارة {i}", "description": f"وصف قصير {i}",
                 "steps": [{"text": f"{STEP} {i}", "tool": "web_search"}],
                 "when_to_use": f"امتى {i}", "check": f"تأكيد {i}"},
                activate=status == S.ACTIVE, lang="ar")
    if status == S.PAUSED:
        S.set_status(sid, S.PAUSED)
    return sid


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"skills": ["userA"]}')


def _system():
    with active_user_profile_context(A):
        return "\n\n".join(context.build_system("userA", "كيفك؟"))


def test_a_draft_or_paused_skill_is_never_in_the_prompt(brain_db, on):  # noqa: F811
    with active_user_profile_context(A):
        _skill(1)
        _skill(2, S.DRAFT)
        _skill(3, S.PAUSED)
    system = _system()
    assert "- مهارة 1: وصف قصير 1" in system
    assert "مهارة 2" not in system and "مهارة 3" not in system
    assert prompt_rules.SKILLS_RULE.strip() in system


def test_fifty_skills_put_only_names_and_short_words_in_the_prompt(brain_db, on):  # noqa: F811
    with active_user_profile_context(A):
        empty = len(context.skills_block("userA"))
        for i in range(50):
            _skill(i)
        block = context.skills_block("userA")
    assert empty == 0
    assert STEP not in block and "تأكيد" not in block
    lines = block.splitlines()[1:]
    assert len(lines) == 50
    assert sum(":" in line for line in lines) == context.SKILLS_WITH_WORDS
    assert sum("امتى" in line for line in lines) == context.SKILLS_WITH_WHEN
    # Fifty names, thirty with a short description, twenty with when they are used: well under
    # 1,500 tokens (four characters a token is generous for Arabic) on top of the turn.
    assert len(block) < 1500 * 2


def test_a_skill_asked_for_in_other_words_is_found_by_when_it_is_used(brain_db, on):  # noqa: F811
    # «عرّفي عن حالك» never opened «عرض مشروع ساندي»: its when-to-use covered it, but the model
    # saw only the name and the description.
    with active_user_profile_context(A):
        S.add({"name": "عرض مشروع ساندي", "description": "أعرض المشروع لضيف",
               "steps": [{"text": "احكي عن ساندي وشو بتعمل"}],
               "when_to_use": "لما يطلب منك تعرّفي عن حالك أو introduce yourself"},
              activate=True, lang="ar")
        block = context.skills_block("userA")
    assert "introduce yourself" in block and "تعرّفي عن حالك" in block


def test_long_when_to_use_words_keep_the_block_bounded(brain_db, on):  # noqa: F811
    with active_user_profile_context(A):
        for i in range(context.SKILLS_IN_PROMPT):
            S.add({"name": f"مهارة {i}", "description": "و" * S.MAX_DESCRIPTION,
                   "steps": [{"text": "خطوة"}], "when_to_use": f"امتى {i} " + "ك" * (S.MAX_WORDS - 20)},
                  activate=True, lang="ar")
        block = context.skills_block("userA")
    whens = [line.split("امتى", 1)[1] for line in block.splitlines() if "امتى" in line]
    assert len(whens) == context.SKILLS_WITH_WHEN
    assert all(len(w) <= context.WHEN_CHARS + 2 for w in whens)
    # Sixty names, thirty full descriptions and twenty cut when-to-use lines at most.
    assert len(block) < 8000


def test_at_most_sixty_and_the_most_recently_used_first(brain_db, on):  # noqa: F811
    with active_user_profile_context(A):
        ids = [_skill(i) for i in range(65)]
        S.used(ids[0])
        lines = context.skills_block("userA").splitlines()[1:]
    assert len(lines) == context.SKILLS_IN_PROMPT and lines[0].startswith("- مهارة 0:")


def test_without_the_switch_no_rule_and_no_list(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    with active_user_profile_context(A):
        _skill(1)
    system = _system()
    assert "مهارة 1" not in system and prompt_rules.SKILLS_RULE.strip() not in system

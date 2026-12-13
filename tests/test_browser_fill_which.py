"""«عبّيلي نموذج الحجز بإسمي وتاريخ عشرين ديسمبر» with no page (his report, 10 Dec 2026): she
asks which form, never opens a guess; the site of his last fill in this chat is offered."""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401
from test_browser_fill import ARGS, _fill, _level, world  # noqa: F401

from app.brain import lang, tools
from app.brain.ctx import TurnCtx
from app.utils.user_profiles import active_user_profile_context


def _no_link(language, thread="t1"):
    with active_user_profile_context(A), lang.using(language):
        ctx = TurnCtx(user_id="userA", thread_id=thread)
        return tools.execute("page_fill", {**ARGS, "url": ""}, ctx)


@pytest.mark.parametrize("language, words", [("ar", "أي نموذج"), ("en", "Which form")])
def test_no_page_asks_which_form_and_opens_nothing(world, language, words):  # noqa: F811
    out = _no_link(language)
    assert out["ok"] is False and words in out["reply"] and world.opened == []


def test_the_site_of_his_last_fill_here_is_offered(world):  # noqa: F811
    _level("submit")
    _fill("en")
    opened = len(world.opened)
    out = _no_link("en")
    assert "forms.example.com" in out["reply"] and len(world.opened) == opened


def test_another_chats_fill_is_not_offered(world):  # noqa: F811
    _level("submit")
    _fill("en")
    out = _no_link("en", thread="t2")
    assert "forms.example.com" not in out["reply"]

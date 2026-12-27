"""What she writes for him to send is his: the rule reaches every chat turn after the line that allows
her emoji, and a text he asked for in another language stays in it."""
from __future__ import annotations

import pytest
from brain_fakes import A, ScriptedModel, brain_db, system_of, text_reply  # noqa: F401

from app.brain import lang, language_guard, loop, stm
from app.brain.prompt_rules import CHAT_CHANNEL, FOR_OTHERS_RULE
from app.utils.user_profiles import active_user_profile_context

ENGLISH = "The offer is ready and we start on Sunday."


def _turn(message, *replies):
    model = ScriptedModel(*(text_reply(r) for r in replies))
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA", complete=model)["final_response"], model


def test_the_rule_for_a_text_of_his_comes_after_the_line_that_allows_her_emoji(brain_db):  # noqa: F811
    _, model = _turn("اكتبيلي رسالة لخالد", "مرحباً خالد")
    prompt = system_of(model.seen[0])
    assert -1 < prompt.index(CHAT_CHANNEL.strip()) < prompt.index(FOR_OTHERS_RULE.strip())


def test_a_translation_he_asked_for_is_not_turned_back(brain_db):  # noqa: F811
    said, model = _turn("ترجميلي هالجملة للإنجليزي: العرض جاهز وبنبدأ الأحد", ENGLISH)
    assert said == ENGLISH and len(model.seen) == 1


def test_what_goes_on_from_it_stays_and_ordinary_talk_after_is_read_again(brain_db):  # noqa: F811
    stm.save("userA", "userA", "ترجميلي للإنجليزي: العرض جاهز", ENGLISH)
    assert _turn("خليها أقصر", "The offer is ready.")[0] == "The offer is ready."
    stm.save("userA", "userA", "شكراً", "العفو")
    assert _turn("كيفك", "I am good today", "منيحة")[0] == "منيحة"


@pytest.mark.parametrize("language, message, other", [
    (lang.AR, "اكتبي إيميل بالانجليزي", True), (lang.AR, "ترجمي للإنجليزية", True), (lang.AR, "شو أخبارك", False),
    (lang.AR, "شغّلي وضع التركيز", False),
    (lang.EN, "translate this to Arabic", True), (lang.EN, "how are you", False)])
def test_only_a_language_he_names_is_asked_for(language, message, other):
    with lang.using(language):
        assert language_guard.asked_other(message) is other

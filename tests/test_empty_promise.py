"""«Let me check» with no tool behind it is never the whole answer.

On 21 Dec 2026 the chat said «خليني أشوف» and stopped there: the light step wrote its line
before a lookup and never called the tool, and plain text that claims no write stood as the
answer. Every such turn in the production log ended with no tool and only the light model asked.
"""
from __future__ import annotations

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.brain import honesty, loop, loop_steps, model, responses
from app.utils.user_profiles import active_user_profile_context

PROMISES = ["خليني أشوف 👀", "لحظة، بشوفلك الطقس برام الله", "هلأ بدوّرلك على الموضوع",
            "ثانية وحدة يا عيوني", "رح أتأكد من مواعيدك", "عم بفحص قائمتك",
            "هلأ بضيفها إلك", "خليني أطفيلك الضو", "رح أذكّرك الساعة سبعة.", "رح أرسل لك رسالة بكرا",
            "تمام، رح أصحيك الساعة ٥", "Let me check your list", "One moment…",
            "I'll look that up for you", "I'm checking the weather now", "Hold on a sec",
            "Sure! Let me just pull that up."]
ANSWERS = ["أهلين! كيفك؟", "بدك أشوفلك الطقس؟", "بشوف إنه الفكرة حلوة", "الاجتماع بعد دقيقة",
           "Want me to check the weather?", "Let me know if you need anything",
           "The sky is blue because of scattering.", "I can look things up when you ask.",
           "بقدر أضيفلك مهام وأذكرك فيها."]


@pytest.mark.parametrize("text", PROMISES)
def test_a_promise_to_look_or_do_is_seen(text):
    assert honesty.promises(text)


@pytest.mark.parametrize("text", ANSWERS)
def test_an_answer_or_an_offer_is_no_promise(text):
    assert not honesty.promises(text)


def test_a_reminder_promised_after_the_tool_set_it_is_kept():
    assert not honesty.promises("رح أذكّرك الساعة سبعة.", ["schedule"])
    assert honesty.promises("خليني أشوف", ["recall"])


@pytest.mark.parametrize("message, promise, answer", [
    ("شو في عندي اليوم؟", "خليني أشوف 👀", "ما عندك إشي اليوم."),
    ("what do I have today?", "Let me check…", "Nothing on your list today.")])
def test_a_light_answer_that_only_promises_goes_to_the_big_model(brain_db, monkeypatch,  # noqa: F811
                                                                 message, promise, answer):
    monkeypatch.setenv("SANDY_FLAGS", '{"responses_api": ["userA"]}')
    monkeypatch.setattr("app.config.SANDY_LIGHT_DEPLOYMENT", "", raising=False)
    monkeypatch.setattr(model, "primary", lambda *a, **k: text_reply(promise))
    big = ScriptedModel(tools_reply(call("recall", list="tasks")), text_reply(answer))
    monkeypatch.setattr(responses, "complete", big)
    with active_user_profile_context(A):
        out = loop.run_turn(message, user_id="userA", chat_id="userA")
    assert out["final_response"] == answer
    assert out["tools_used"] == ["recall"]


@pytest.mark.parametrize("message, promise", [("شو في عندي اليوم؟", "لحظة، بشوفلك"),
                                              ("what do I have today?", "Let me check.")])
def test_the_big_models_own_promise_is_asked_to_be_kept_once(brain_db, message, promise):  # noqa: F811
    kept = ScriptedModel(text_reply(promise), tools_reply(call("recall", list="tasks")),
                         text_reply("ok 1"))
    with active_user_profile_context(A):
        out = loop.run_turn(message, user_id="userA", chat_id="userA", complete=kept)
    assert out["tools_used"] == ["recall"] and promise not in out["final_response"]
    assert loop_steps.PROMISE_NOTE in kept.seen[1][-1]["content"]


def test_a_second_promise_ends_the_turn(brain_db):  # noqa: F811
    stubborn = ScriptedModel(*[text_reply("Let me check.")] * 5)
    with active_user_profile_context(A):
        loop.run_turn("what do I have today?", user_id="userA", chat_id="userA",
                      complete=stubborn)
    assert len(stubborn.seen) == 2

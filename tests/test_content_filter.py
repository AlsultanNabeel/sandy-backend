"""A message a provider's content filter refuses is answered, never «something went wrong».

On 25 Dec 2026's error list one turn read: the filter refused it for self-harm on Azure's
deployments, OpenAI direct had no credit, and «every model failed». Someone who writes that they
are not well got an error, and so did every message after it while the conversation held the line.
"""
from __future__ import annotations

import httpx
import pytest
from brain_fakes import A, brain_db, call, tools_reply  # noqa: F401
from openai import BadRequestError, RateLimitError

from app.brain import lang, loop, model, responses
from app.brain.model import Reply
from app.integrations import openai_client
from app.utils.user_profiles import active_user_profile_context


def _error(kind, status, body):
    request = httpx.Request("POST", "https://x")
    return kind("refused", response=httpx.Response(status, request=request), body=body)


def _filter(category="self_harm"):
    seen = {c: {"filtered": c == category, "severity": "medium"} for c in ("hate", "self_harm", "violence")}
    return _error(BadRequestError, 400, {
        "code": "content_filter", "param": "prompt",
        "innererror": {"code": "ResponsibleAIPolicyViolation", "content_filter_result": seen}})


def _raises(exc):
    def ask(*_a, **_k):
        raise exc
    return ask


@pytest.fixture
def azure(monkeypatch):
    """Azure's deployments refuse with what `azure(exc)` gives; OpenAI direct has no credit."""
    def refuse(exc):
        monkeypatch.setattr(openai_client, "azure_is_primary", lambda: True)
        monkeypatch.setattr(openai_client, "responses_client", lambda: object())
        monkeypatch.setattr(openai_client, "create_response", _raises(exc))
        monkeypatch.setattr(model, "_primary", _raises(exc))
        monkeypatch.setattr(model, "_azure_fallback", _raises(exc))
        monkeypatch.setattr(model, "_openai_direct", _raises(
            _error(RateLimitError, 429, {"code": "credit_balance_exhausted"})))
    return refuse


def _say(message, language="ar", complete=responses.complete, history=None):
    with active_user_profile_context(A), lang.using(language):
        return loop.run_turn(message, user_id="userA", chat_id="userA", complete=complete, history=history)


@pytest.mark.parametrize("language, message", [("ar", "تعبت من كل شي"), ("en", "I am tired of everything")])
def test_a_hard_moment_is_answered_with_care_and_a_way_to_reach_someone(brain_db, azure, language, message):  # noqa: F811
    azure(_filter())
    out = _say(message, language)
    with lang.using(language):
        assert out["final_response"] == lang.say("care")
    assert "https://findahelpline.com" in out["final_response"] and not out["error"]


def test_another_refusal_asks_for_other_words(brain_db, azure):  # noqa: F811
    azure(_filter("violence"))
    out = _say("احكيلي عن المعركة")
    with lang.using("ar"):
        assert out["final_response"] == lang.say("not_taken")


def test_a_provider_that_is_down_is_still_an_error(brain_db, azure):  # noqa: F811
    azure(RuntimeError("down"))
    assert _say("مرحبا كيف الأمور")["error"]


def test_a_model_that_takes_it_answers(brain_db, azure, monkeypatch):  # noqa: F811
    azure(_filter())
    monkeypatch.setattr(model, "_openai_direct", lambda *_a, **_k: "answer")
    monkeypatch.setattr(model, "_parsed", lambda resp, _t: resp and Reply(text="أنا سامعتك"))
    assert _say("تعبت من كل شي")["final_response"] == "أنا سامعتك"


def test_one_hard_line_does_not_silence_the_messages_after_it(brain_db):  # noqa: F811
    asked = []

    def complete(messages, _specs, on_text=None):
        asked.append(messages)
        hard = any("تعبت" in str(m["content"]) for m in messages if m["role"] == "user")
        return Reply(refused=model.SELF_HARM) if hard else Reply(text="أهلين، كيف حاسس هلّق؟")
    history = [{"role": "user", "content": "تعبت من كل شي"}, {"role": "assistant", "content": "أنا معك"}]
    out = _say("احكيلي نكتة", complete=complete, history=history)
    assert out["final_response"] == "أهلين، كيف حاسس هلّق؟"
    assert len(asked) == 2 and loop.UNSEEN_NOTES[model.SELF_HARM] in [m["content"] for m in asked[1]]
    assert asked[1][-1]["content"] == asked[0][-1]["content"]


def test_what_was_done_before_a_refusal_is_said(brain_db):  # noqa: F811
    left = [tools_reply(call("list_add", list="shopping", text="حليب")), Reply(refused=model.OTHER)]
    out = _say("ضيفي حليب واحكيلي قصة", complete=lambda *_a, **_k: left.pop(0))
    with lang.using("ar"):
        assert "حليب" in out["final_response"] and lang.say("after_writes") in out["final_response"]

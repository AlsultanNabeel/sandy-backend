"""The light step (`brain/router.py`): a chat turn's first step goes to the light chat
deployment, and the big model takes the step and the rest of the turn the moment a tool is
needed, the light one fails, or it claims a write no tool made."""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401

from app.brain import loop, model, responses
from app.features import users_store
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def steps(monkeypatch):
    """The owner's account on the Responses path; each model answers from its own script and
    every step says which one it went to."""
    monkeypatch.setenv("SANDY_FLAGS", '{"responses_api": ["userA"]}')
    monkeypatch.setattr("app.config.SANDY_LIGHT_DEPLOYMENT", "", raising=False)
    asked, light, big = [], [], []

    def light_step(messages, tools, on_text=None, *, model_hint=None, deadline=None,
                   until_tool=False):
        # Stopping at its first tool call is what makes a handed-off turn cost no more than
        # the light model's first tokens (`model._from_stream`).
        assert until_tool, "the light step must stop at its first tool call"
        asked.append(("light", model_hint))
        out = light.pop(0)
        if isinstance(out, Exception):
            raise out
        if on_text is not None and out.text:
            on_text(out.text)
        return out

    def big_step(messages, tools, on_text=None):
        asked.append(("big", None))
        out = big.pop(0)
        if on_text is not None and out.text:
            on_text(out.text)
        return out
    monkeypatch.setattr(model, "primary", light_step)
    monkeypatch.setattr(responses, "complete", big_step)
    return asked, light, big


def _turn(message, user="userA"):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id=user, chat_id=user, source="web")


def test_a_plain_answer_is_the_light_models_alone(brain_db, steps):  # noqa: F811
    asked, light, _big = steps
    light.append(model.Reply(text="أهلين! كيفك؟"))
    assert _turn("مرحبا")["final_response"] == "أهلين! كيفك؟"
    assert asked == [("light", None)]


def test_a_tool_hands_the_step_and_the_rest_of_the_turn_to_the_big_model(brain_db, steps):  # noqa: F811
    asked, light, big = steps
    light.append(model.Reply(tool_calls=[model.ToolCall("x1", "list_add",
                                                        {"list": "shopping", "text": "خبز"})]))
    big += [model.Reply(tool_calls=[model.ToolCall("c1", "list_add",
                                                   {"list": "shopping", "text": "حليب"})]),
            model.Reply(text="ضفت الحليب ✅")]
    assert _turn("ضيفي حليب")["final_response"] == "ضفت الحليب ✅"
    # The light model's tool call is never run: which tool, and with what, is the big model's.
    assert asked == [("light", None), ("big", None), ("big", None)]


def test_a_failed_light_step_is_asked_of_the_big_model(brain_db, steps):  # noqa: F811
    asked, light, big = steps
    light.append(RuntimeError("[OpenAI] Circuit OPEN"))
    big.append(model.Reply(text="أهلين"))
    assert _turn("مرحبا")["final_response"] == "أهلين"
    assert asked == [("light", None), ("big", None)]


@pytest.mark.parametrize("message, said", [("ضيفي حليب", "ضفت الحليب ✅"),
                                           ("add milk", "Added the milk ✅")])
def test_a_write_the_light_model_claims_with_no_tool_goes_to_the_big_model(brain_db, steps,  # noqa: F811
                                                                         message, said):
    asked, light, big = steps
    light.append(model.Reply(text=said))
    big += [model.Reply(tool_calls=[model.ToolCall("c1", "list_add",
                                                   {"list": "shopping", "text": "حليب"})]),
            model.Reply(text=said)]
    assert _turn(message)["final_response"] == said
    assert asked == [("light", None), ("big", None), ("big", None)]


def test_a_named_light_deployment_is_the_one_asked(brain_db, steps, monkeypatch):  # noqa: F811
    asked, light, _big = steps
    monkeypatch.setattr("app.config.SANDY_LIGHT_DEPLOYMENT", "gpt-4.1-mini", raising=False)
    light.append(model.Reply(text="أهلين"))
    _turn("مرحبا")
    assert asked == [("light", "gpt-4.1-mini")]


def test_his_choice_of_the_big_model_sends_it_every_step_and_only_his(brain_db, steps, monkeypatch):  # noqa: F811
    asked, light, big = steps
    monkeypatch.setenv("SANDY_FLAGS", '{"responses_api": ["userA", "userB"]}')
    brain_db["sandy_users"].insert_many([{"_id": "userA"}, {"_id": "userB"}])
    assert users_store.set_persona("userA", reply_model="big")
    big.append(model.Reply(text="أهلين"))
    _turn("مرحبا")
    assert asked == [("big", None)]
    asked.clear()
    light.append(model.Reply(text="أهلين"))
    _turn("مرحبا", user="userB")
    assert asked == [("light", None)]


def test_on_chat_completions_already_there_is_no_light_step(brain_db, steps, monkeypatch):  # noqa: F811
    # Off the Responses path the big step is the chat deployment itself: asking it twice
    # would only cost time.
    asked, _light, _big = steps
    monkeypatch.setattr(model, "complete", lambda m, t, on_text=None: asked.append(("chat", None))
                        or model.Reply(text="أهلين"))
    _turn("مرحبا", user="userB")
    assert asked == [("chat", None)]

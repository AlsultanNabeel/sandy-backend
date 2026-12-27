"""A model that fails or is cut in the middle of a turn: what was done is said, nothing runs on
cut arguments, and a turn that wrote never comes back as an error (a resend would run it twice)."""
from __future__ import annotations

from types import SimpleNamespace as NS

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.blocks import changes, items
from app.brain import lang, loop, model, responses, tools
from app.brain.ctx import TurnCtx
from app.integrations import openai_client
from app.utils.user_profiles import active_user_profile_context


def _turn(complete, message="ضيفي حليب", language="ar"):
    with active_user_profile_context(A), lang.using(language):
        return loop.run_turn(message, user_id="userA", chat_id="userA", complete=complete)


def _script(*replies):
    left = list(replies)
    return lambda messages, specs, on_text=None: left.pop(0)


@pytest.mark.parametrize("language", ["ar", "en"])
def test_what_was_done_is_said_when_the_next_step_fails(brain_db, language):  # noqa: F811
    message = "ضيفي حليب وكم الساعة بطوكيو" if language == "ar" else "add milk and what time is it in Tokyo"
    out = _turn(_script(tools_reply(call("list_add", list="shopping", text="حليب")), None), message, language)
    with lang.using(language):
        assert "حليب" in out["final_response"] and lang.say("after_writes") in out["final_response"]
        assert lang.say("no_answer_now") not in out["final_response"]
    assert not out.get("error")
    with active_user_profile_context(A):
        assert [i["text"] for i in items.match_pool("shopping", done=False)] == ["حليب"]


def test_with_nothing_done_a_failure_is_still_an_error(brain_db):  # noqa: F811
    assert lang.say("no_answer_now") in _turn(_script(None))["final_response"]


def test_a_failed_read_of_what_to_undo_never_fails_the_turn(brain_db, monkeypatch):  # noqa: F811
    def down(turn):
        raise ConnectionError("mongo blinked")
    monkeypatch.setattr(changes, "of_turn", down)
    out = _turn(ScriptedModel(tools_reply(call("list_add", list="shopping", text="حليب", qty=2)), text_reply("ضفته ✅")))
    assert out["final_response"].startswith("ضفته")


def _chunk(text=None, tool=None, end=None):
    calls = [NS(index=0, id="c1", function=NS(name=tool[0], arguments=tool[1]))] if tool else None
    return NS(choices=[NS(delta=NS(content=text, tool_calls=calls), finish_reason=end)])


def test_cut_arguments_run_nothing_and_the_model_is_told(brain_db):  # noqa: F811
    reply = model._from_stream([_chunk(tool=("list_add", '{"list": "shopping", "te')), _chunk(end="length")], print)
    with active_user_profile_context(A):
        out = tools.execute("list_add", reply.tool_calls[0].args, TurnCtx(user_id="userA"))
        assert out["ok"] is False and "cut" in out["error"]
        assert items.match_pool("shopping", done=False) == []


def test_empty_arguments_are_not_cut_ones():
    assert model._parse_args("") == {} and model._parse_args("{}") == {} and model._parse_args(None) == {}


@pytest.mark.parametrize("end, cut", [("length", True), ("stop", False)])
def test_an_answer_that_stopped_at_the_limit_says_so(brain_db, end, cut):  # noqa: F811
    streamed = model._from_stream([_chunk("الجزء الأول"), _chunk(end=end)], lambda t: None)
    whole = model._whole(NS(message=NS(content="الجزء الأول", tool_calls=None), finish_reason=end))
    for reply in (streamed, whole):
        assert reply.cut is cut
        out = _turn(_script(reply), "اشرحيلي")
        assert (lang.say("reply_cut") in out["final_response"]) is cut


def _incomplete(text, why="max_output_tokens"):
    output = [NS(type="message", content=[NS(type="output_text", text=text)], model_dump=lambda **k: {})] if text else []
    return NS(output=output, status="incomplete", incomplete_details=NS(reason=why), usage=None, model="m")


def test_the_responses_api_cut_at_its_limit_is_kept_not_asked_again(monkeypatch):
    monkeypatch.setattr(openai_client, "responses_client", lambda: object())
    monkeypatch.setattr(model, "complete", lambda *a, **k: "chat completions")
    events = [NS(type="response.output_text.delta", delta="نص"), NS(type="response.incomplete", response=_incomplete("نص"))]
    monkeypatch.setattr(openai_client, "create_response", lambda **kw: iter(events) if kw.get("stream") else _incomplete("نص"))
    for on_text in (None, lambda t: None):
        reply = responses.complete([], [], on_text)
        assert reply.text == "نص" and reply.cut
    # Stopped for another reason, or with nothing said at all: the other path answers.
    monkeypatch.setattr(openai_client, "create_response", lambda **kw: _incomplete(""))
    assert responses.complete([], []) == "chat completions"

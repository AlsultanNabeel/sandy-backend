"""What the provider's prompt cache needs (H1): it reuses a prompt only up to the first byte
that changed, tools included. So the tools and the steady part are the same from turn to turn,
and each step of a turn sends the step before it whole, with more after it."""
from __future__ import annotations

import json

from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.brain import loop
from app.utils.user_profiles import active_user_profile_context


class _Recording(ScriptedModel):
    def __init__(self, *replies):
        super().__init__(*replies)
        self.tools = []

    def __call__(self, messages, tools, on_text=None):
        self.tools.append(json.dumps(tools, ensure_ascii=False))
        return super().__call__(messages, tools, on_text)


def _turn(model, message):
    with active_user_profile_context(A):
        loop.run_turn(message, user_id="userA", chat_id="userA", source="web",
                      pending_state=None, complete=model)
    return model


def test_tools_and_the_steady_part_do_not_change_between_turns(brain_db):  # noqa: F811
    first = _turn(_Recording(tools_reply(call("recall", query="أكل")), text_reply("لقيت")), "شو أكلت؟")
    second = _turn(_Recording(tools_reply(call("list_add", list="shopping", text="حليب")),
                              text_reply("ضفته")), "ضيفي حليب")
    third = _turn(_Recording(text_reply("أهلين")), "مرحبا")
    assert len({*first.tools, *second.tools, *third.tools}) == 1
    assert first.seen[0][0] == second.seen[0][0] == third.seen[0][0]
    # The conversation sits between the steady part and the changing one, so the next turn
    # keeps the last one's history as cached prefix too.
    assert third.seen[0][1:5] == [m for m in third.seen[0] if m["role"] != "system"][:4]


def test_each_step_sends_the_one_before_it_whole(brain_db):  # noqa: F811
    model = _turn(_Recording(tools_reply(call("recall", query="أكل")),
                             tools_reply(call("recall", cid="c2", query="شرب")),
                             text_reply("لقيت")), "شو أكلت وشربت؟")
    for before, after in zip(model.seen, model.seen[1:]):
        assert after[:len(before)] == before and len(after) > len(before)

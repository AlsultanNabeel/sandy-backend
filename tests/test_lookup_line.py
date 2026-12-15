"""Her line before a lookup (H2): written with the tool call, on his screen before the tool and
the second call, and kept above the answer. Never before a change, never on the call."""
from __future__ import annotations

from brain_fakes import A, ScriptedModel, brain_db, call, system_of, text_reply  # noqa: F401

from app.brain import context, loop
from app.brain.model import Reply, clear_stream_hooks, set_stream_hooks
from app.utils.user_profiles import active_user_profile_context

LINE = "ثانية، بشوفلك شو صرفت عالأكل هالشهر 🧾"
ANSWER = "صرفت ٤٠٠ عالأكل هالشهر."


def _turn(model, message, source="web"):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA", source=source,
                             pending_state=None, complete=model)


def _streamed(model, message):
    chunks = []
    set_stream_hooks(on_start=lambda: None, on_chunk=chunks.append)
    try:
        state = _turn(model, message)
    finally:
        clear_stream_hooks()
    return state, chunks


def test_the_line_before_a_lookup_stays_above_the_answer(brain_db):  # noqa: F811
    model = ScriptedModel(Reply(text=LINE, tool_calls=[call("recall", query="أكل", kind="expense")]),
                          text_reply(ANSWER))
    state, chunks = _streamed(model, "قديش صرفت عالأكل هالشهر؟")
    # Shown first, before the tool ran, and never wiped by the second call's first piece.
    assert chunks[0] == LINE
    assert all(c.startswith(LINE) for c in chunks)
    assert chunks[-1] == state["final_response"] == f"{LINE}\n\n{ANSWER}"
    # The second call knows it already said it.
    assert model.seen[1][-2]["role"] == "assistant" and model.seen[1][-2]["content"] == LINE


def test_no_line_is_kept_before_a_change(brain_db):  # noqa: F811
    model = ScriptedModel(Reply(text="هلأ بضيفه", tool_calls=[call("list_add", list="shopping", text="حليب")]),
                          text_reply("ضفت الحليب"))
    state, chunks = _streamed(model, "ضيفي حليب")
    assert state["final_response"] == "ضفت الحليب" and chunks[-1] == "ضفت الحليب"


def test_no_line_without_a_stream(brain_db):  # noqa: F811
    # /api/agent answers whole: a line there makes nothing sooner, so the answer stands alone.
    model = ScriptedModel(Reply(text=LINE, tool_calls=[call("recall", query="أكل")]), text_reply(ANSWER))
    assert _turn(model, "قديش صرفت عالأكل؟")["final_response"] == ANSWER


def test_the_rule_is_the_chats_only(brain_db):  # noqa: F811
    chat = ScriptedModel(text_reply("أهلين"))
    _turn(chat, "مرحبا")
    assert context.LOOKUP_LINE_RULE.strip() in chat.seen[0][0]["content"]  # the steady part, cached
    spoken = ScriptedModel(text_reply("أهلين"))
    _turn(spoken, "مرحبا", source="voice")
    assert context.LOOKUP_LINE_RULE.strip() not in system_of(spoken.seen[0])

"""The loop: tool call -> result -> answer, the step cap, streaming, the fast path, STM."""
from __future__ import annotations

import json

import pytest

from brain_fakes import (A, ScriptedModel, brain_db, call, on_node, system_of, text_reply,  # noqa: F401
                         tools_reply)

from app.blocks import items
from app.brain import lang, loop
from app.brain.model import Reply, clear_stream_hooks, set_stream_hooks
from app.utils.user_profiles import active_user_profile_context
from app.integrations.robot_link import Sent


def _turn(model, message="ضيفي حليب", pending=None):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA", source="web",
                             pending_state=pending, complete=model)


def test_tool_call_then_result_then_answer(brain_db):  # noqa: F811
    model = ScriptedModel(tools_reply(call("list_add", list="shopping", text="حليب")),
                          text_reply("ضفت الحليب لقائمة التسوق"))
    state = _turn(model)
    assert state["final_response"] == "ضفت الحليب لقائمة التسوق"
    assert state["tools_used"] == ["list_add"]
    with active_user_profile_context(A):
        assert [i["text"] for i in items.list_items("shopping")] == ["حليب"]
    # The second call saw the tool's result as a tool message tied to the call id.
    tool_msg = model.seen[1][-1]
    assert tool_msg["role"] == "tool" and tool_msg["tool_call_id"] == "c1"
    assert json.loads(tool_msg["content"])["ok"] is True
    assert model.seen[1][-2]["tool_calls"][0]["function"]["name"] == "list_add"


def test_plain_chat_is_one_call(brain_db):  # noqa: F811
    model = ScriptedModel(text_reply("أهلين!"))
    state = _turn(model, "مرحبا")
    assert state["final_response"] == "أهلين!" and len(model.seen) == 1
    steady, changing = model.seen[0][0], model.seen[0][-2]
    assert steady["role"] == changing["role"] == "system" and "الآن:" in changing["content"]
    assert "الآن:" not in steady["content"]  # the clock never breaks the cached prefix


def test_iteration_cap_is_six_model_calls(brain_db):  # noqa: F811
    model = ScriptedModel(*[tools_reply(call("recall", cid=f"c{i}", query="x"))
                            for i in range(10)])
    state = _turn(model, "دوري")
    assert len(model.seen) == loop.MAX_STEPS == 6
    assert state["final_response"] == lang.PHRASES["gave_up"]["ar"]


def test_model_down_gives_the_error_sentence(brain_db):  # noqa: F811
    state = _turn(lambda m, t, on_text=None: None, "مرحبا")
    assert state["final_response"] == lang.PHRASES["error"]["ar"] and state["error"]


def test_the_final_text_streams_through_the_hooks(brain_db):  # noqa: F811
    chunks = []
    set_stream_hooks(on_start=lambda: None, on_chunk=chunks.append)
    try:
        _turn(ScriptedModel(text_reply("مرحبا فيك")), "هاي")
    finally:
        clear_stream_hooks()
    assert chunks and chunks[-1] == "مرحبا فيك"


def test_each_tool_is_announced_before_it_runs(brain_db):  # noqa: F811
    steps = []
    set_stream_hooks(on_start=lambda: None, on_chunk=lambda c: None, on_step=steps.append)
    try:
        _turn(ScriptedModel(tools_reply(call("list_add", list="shopping", text="حليب")),
                            text_reply("ضفته")))
    finally:
        clear_stream_hooks()
    assert steps == ["list_add"]


def test_the_turn_is_written_to_short_term_memory(brain_db):  # noqa: F811
    _turn(ScriptedModel(text_reply("تمام")), "كيفك")
    from app.brain.stm import recent_turns_for_user
    turns = recent_turns_for_user("userA")
    assert [t["content"] for t in turns] == ["كيفك", "تمام"]
    # ...and the next turn sees it as history.
    model = ScriptedModel(text_reply("اه"))
    _turn(model, "شو حكيت؟")
    assert {"role": "assistant", "content": "تمام"} in model.seen[0]


def test_fast_path_still_wins_with_no_model_call(brain_db, monkeypatch):  # noqa: F811
    from app.features import device_store
    sent = {}

    class _Client:
        def send_to_device(self, address, payload):
            sent[address] = payload
            return Sent(True)

    monkeypatch.setattr("app.integrations.robot_link.get_robot_link", lambda: _Client())
    with active_user_profile_context(A):
        device_store.add_device("living_light", "الضو", "switch", on_node("light"))
    model = ScriptedModel()
    state = _turn(model, "شغل الضو")
    assert model.seen == [] and sent == {"n1/light": "on"}
    assert state["routed_by"] == "fast_path" and "شغّلت" in state["final_response"]


def test_fast_path_steps_aside_while_a_confirmation_is_held(brain_db):  # noqa: F811
    from app.brain import confirm
    held = confirm.hold([{"tool": "list_delete", "args": {"id": "x"}, "summary": "تحذف «x»"}])
    model = ScriptedModel(text_reply("تمام"))
    state = _turn(model, "لا", pending=held)
    assert state["final_response"] == lang.PHRASES["cancelled"]["ar"] and model.seen == []


@pytest.mark.parametrize("language,joined", [("ar", "تحذف «x» وتحذف «y»"),
                                              ("en", "delete «x» and delete «y»")])
def test_two_held_actions_are_one_question_in_the_turns_language(brain_db, language, joined):  # noqa: F811
    from app.brain import confirm
    verb = "تحذف" if language == "ar" else "delete"
    with lang.using(language):
        held = confirm.hold([{"tool": "list_delete", "args": {"id": i}, "summary": f"{verb} «{i}»"}
                             for i in ("x", "y")])
    assert held["summary"] == joined


def test_image_bytes_reach_the_reply(brain_db, monkeypatch):  # noqa: F811
    def fake_image(args, ctx):
        ctx.artifacts["image_bytes"] = b"png"
        return {"ok": True, "reply": "تفضل"}

    monkeypatch.setitem(loop.tools.HANDLERS, "image", fake_image)
    state = _turn(ScriptedModel(tools_reply(call("image", prompt="قطة")),
                                Reply(text="هاي الصورة")), "ارسمي قطة")
    assert state["execution_result"]["image_bytes"] == b"png"


def test_she_knows_it_is_a_chat_and_answers_in_the_messages_language(brain_db):  # noqa: F811
    from app.brain import context
    model = ScriptedModel(text_reply("hi"))
    _turn(model, "how are you today?")
    system = system_of(model.seen[0])
    assert context.CHAT_CHANNEL in system and context.SPOKEN_CHANNEL not in system
    assert system.endswith(context.reply_language("how are you today?"))
    assert "English" in context.reply_language("ok remind me at 5 please")
    assert "بالعربي" in context.reply_language("ذكريني بالـ meeting")


def test_a_spoken_turn_is_told_it_is_heard(brain_db):  # noqa: F811
    from app.brain import context
    model = ScriptedModel(text_reply("أهلين"))
    with active_user_profile_context(A):
        loop.run_turn("مرحبا", user_id="userA", chat_id="userA", source="voice", complete=model)
    assert context.SPOKEN_CHANNEL in system_of(model.seen[0])


def test_a_rewound_turn_takes_back_what_it_did(brain_db):  # noqa: F811
    from app.blocks import _base
    with active_user_profile_context(A):
        keep = items.add("tasks", "قديمة")
        gone = items.add("tasks", "بتنحذف")
    model = ScriptedModel(tools_reply(call("list_add", list="shopping", text="حليب"),
                                      call("list_update", cid="c2", id=keep, text="معدّلة"),
                                      call("list_delete", cid="c3", id=gone)),
                          text_reply("تمام"))
    _turn(model, "رتّبلي القوائم")
    effects = stm_rewind()
    assert [e["op"] for e in effects][:2] == ["created", "updated"]
    with active_user_profile_context(A):
        _base.undo(effects)
        assert items.list_items("shopping") == []
        assert items.get(keep)["text"] == "قديمة"
        assert items.get(gone) is not None


def stm_rewind():
    from app.brain import stm
    return stm.rewind("userA", "userA", text="رتّبلي القوائم")


def test_a_stopped_reply_runs_no_more_tools_and_is_remembered_cut(brain_db):  # noqa: F811
    from app.brain import stm, stops
    scripted = ScriptedModel(tools_reply(call("recall", query="x")),
                             tools_reply(call("list_add", cid="c2", list="shopping", text="حليب")),
                             text_reply("خلص"))

    def model(messages, tools, on_text=None):
        reply = scripted(messages, tools, on_text=on_text)
        stops.request("userA", "userA", "كنت عم")  # the user taps stop while she works
        return reply

    _turn(model, "دوري وضيفي")
    assert len(scripted.seen) == 1, "kept going after the stop"
    with active_user_profile_context(A):
        assert items.list_items("shopping") == []
    last = stm.load("userA", "userA")[-1]
    assert last["content"] == stops.cut("كنت عم") and stops.CUT_NOTE in last["content"]


def test_a_stop_from_before_the_turn_does_not_cut_it(brain_db):  # noqa: F811
    from app.brain import stm, stops
    from datetime import datetime, timedelta, timezone
    from app.db import get_db
    stops.request("userA", "userA", "قديم")
    # It came as the previous turn ended, a few seconds before this one.
    get_db()["turn_stops"].update_one({}, {"$set": {"at": datetime.now(timezone.utc) - timedelta(seconds=3)}})
    _turn(ScriptedModel(text_reply("رد كامل")), "مرحبا")
    assert stm.load("userA", "userA")[-1]["content"] == "رد كامل"


def test_no_take_it_back_undoes_what_the_last_reply_did(brain_db):  # noqa: F811
    # «ضيفي حليب» … «لا خلص احذفيه»: the second turn takes back the first one's add.
    _turn(ScriptedModel(tools_reply(call("list_add", list="shopping", text="حليب")),
                        text_reply("ضفته")), "ضيفي حليب")
    with active_user_profile_context(A):
        assert [i["text"] for i in items.list_items("shopping")] == ["حليب"]
    state = _turn(ScriptedModel(tools_reply(call("undo")), text_reply("شلته")), "لا خلص احذفيه")
    assert state["tools_used"] == ["undo"]
    with active_user_profile_context(A):
        assert items.list_items("shopping") == []
    # Asked again, there is nothing left to take back.
    model = ScriptedModel(tools_reply(call("undo")), text_reply("ما في"))
    _turn(model, "كمان مرة")
    assert json.loads(model.seen[1][-1]["content"])["ok"] is False


def test_an_answer_tool_that_worked_is_the_reply_with_no_second_call(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setitem(loop.tools.HANDLERS, "device_control",
                        lambda args, ctx: {"ok": True, "reply": "شغّلت الضو ✅"})
    model = ScriptedModel(tools_reply(call("device_control", device="ضو", action="on")))
    state = _turn(model, "ممكن تشغليلي الضو لو سمحتي")
    assert state["final_response"] == "شغّلت الضو ✅" and len(model.seen) == 1


def test_a_failed_answer_tool_goes_back_to_the_model(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setitem(loop.tools.HANDLERS, "device_control",
                        lambda args, ctx: {"ok": False, "reply": "ما لقيت جهاز بهالاسم"})
    model = ScriptedModel(tools_reply(call("device_control", device="ضو", action="on")),
                          text_reply("أي ضو قصدك؟"))
    state = _turn(model, "ممكن تشغليلي الضو لو سمحتي")
    assert state["final_response"] == "أي ضو قصدك؟" and len(model.seen) == 2


def test_an_answer_tool_beside_another_tool_still_gets_the_models_reply(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setitem(loop.tools.HANDLERS, "device_control",
                        lambda args, ctx: {"ok": True, "reply": "شغّلت الضو ✅"})
    model = ScriptedModel(tools_reply(call("device_control", device="ضو", action="on"),
                                      call("list_add", list="shopping", text="حليب", cid="c2")),
                          text_reply("شغّلت الضو وضفت الحليب"))
    state = _turn(model, "شغلي الضو وضيفي حليب")
    assert state["final_response"] == "شغّلت الضو وضفت الحليب" and len(model.seen) == 2


def test_slow_independent_tools_run_side_by_side(brain_db, monkeypatch):  # noqa: F811
    import threading
    both_in = threading.Barrier(2, timeout=5)

    def slow(name):
        def run(args, ctx):
            both_in.wait()  # only passes when the other call is running at the same time
            return {"ok": True, "reply": name}
        return run

    monkeypatch.setitem(loop.tools.HANDLERS, "weather", slow("طقس"))
    monkeypatch.setitem(loop.tools.HANDLERS, "web_search", slow("أخبار"))
    model = ScriptedModel(tools_reply(call("weather"), call("web_search", query="أخبار", cid="c2")),
                          text_reply("هيك الطقس والأخبار"))
    state = _turn(model, "شو الطقس وشو آخر الأخبار")
    assert state["final_response"] == "هيك الطقس والأخبار"
    assert [m["tool_call_id"] for m in model.seen[1] if m.get("role") == "tool"] == ["c1", "c2"]

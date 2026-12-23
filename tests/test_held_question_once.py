"""A held question is answered once, whoever sends the answer twice, and a turn that ends late neither
loses a question asked meanwhile nor brings an answered one back."""
from __future__ import annotations

import threading

import pytest
from brain_fakes import A, ScriptedModel, brain_db, text_reply  # noqa: F401

from app.brain import confirm, loop, pending, tools, voice
from app.utils.user_profiles import active_user_profile_context

T = "c1" * 16


def _held(tool="list_delete", summary="تحذف «حليب»"):
    return confirm.hold([{"tool": tool, "args": {}, "summary": summary}])


@pytest.fixture
def ran(monkeypatch):
    """The held tool, slow enough that a second yes comes while it runs."""
    calls, busy, go = [], threading.Event(), threading.Event()

    def slow(args, ctx):
        calls.append(ctx.thread_id or "voice")
        busy.set()
        go.wait(3)
        return {"ok": True, "reply": "حذفت"}
    monkeypatch.setitem(tools.HANDLERS, "list_delete", slow)
    return calls, busy, go


def _turn(db, message, loaded, model=None):
    with active_user_profile_context(A):
        state = loop.run_turn(message, user_id="userA", chat_id="userA", source="web", conversation_id=T,
                              pending_state=loaded, complete=model or ScriptedModel(),
                              claim=lambda n: pending.claim(T, "userA", db, n) is not None)
        pending.save(T, "userA", db, state["pending_state"], loaded)
    return state


def _stored(db):
    return confirm.live(pending.load(T, "userA", db))


def test_two_yeses_run_it_once(brain_db, ran):  # noqa: F811
    calls, busy, go = ran
    pending.save(T, "userA", brain_db, _held(), None)
    loaded = pending.load(T, "userA", brain_db)
    first = threading.Thread(target=_turn, args=(brain_db, "اه", loaded))
    first.start()
    assert busy.wait(3)
    second = _turn(brain_db, "اه", loaded)
    go.set()
    first.join()
    assert len(calls) == 1 and "وصلني جوابك" in second["final_response"]
    assert _stored(brain_db) is None


def test_two_yeses_on_the_call_run_it_once(brain_db, ran, monkeypatch):  # noqa: F811
    calls, _, go = ran
    go.set()
    held = _held()
    pending.save(voice.VOICE_THREAD, "userA", brain_db, held, None)
    monkeypatch.setattr(voice.P, "load", lambda *a: held)          # both read it before either ran
    with active_user_profile_context(A):
        voice.dispatch("confirm", {}, "userA", heard="اه")
        again = voice.dispatch("confirm", {}, "userA", heard="اه")
    assert len(calls) == 1 and "وصلني جوابك" in again["reply"]


def test_a_question_answered_on_the_hub_does_not_come_back_with_a_slow_turn(brain_db):  # noqa: F811
    pending.save(T, "userA", brain_db, _held(), None)
    loaded = pending.load(T, "userA", brain_db)
    assert pending.claim(T, "userA", brain_db, loaded["nonce"])
    _turn(brain_db, "شو الطقس", loaded, ScriptedModel(text_reply("مشمس")))
    assert _stored(brain_db) is None
    # The hub's own turn then ends, and clears it.
    pending.save(T, "userA", brain_db, None, loaded)
    assert pending.load(T, "userA", brain_db) is None


@pytest.mark.parametrize("before", [False, True])
def test_a_question_asked_while_a_turn_ran_is_still_there_after_it(brain_db, before):  # noqa: F811
    if before:
        pending.save(T, "userA", brain_db, _held(), None)
    loaded = pending.load(T, "userA", brain_db)
    fill = _held("page_fill", "أبعت النموذج")
    pending.save(T, "userA", brain_db, fill, None)                 # a fill in the background asks
    pending.save(T, "userA", brain_db, None, loaded)                # the turn that began before it ends
    kept = _stored(brain_db)
    assert kept["steps"][0]["tool"] == "page_fill"
    assert bool(kept.get("then")) is before                          # what waited is behind it, not lost


def test_a_turns_own_question_goes_first_and_the_other_waits_behind(brain_db):  # noqa: F811
    pending.save(T, "userA", brain_db, _held("page_fill", "أبعت النموذج"), None)
    pending.save(T, "userA", brain_db, _held(), None)
    kept = _stored(brain_db)
    assert [kept["steps"][0]["tool"], kept["then"]["steps"][0]["tool"]] == ["list_delete", "page_fill"]


def test_one_failed_read_leaves_the_question_where_it_is(brain_db, monkeypatch):  # noqa: F811
    pending.save(T, "userA", brain_db, _held(), None)
    real = pending._COLL

    class Down:
        def __getitem__(self, name):
            raise ConnectionError("blinked")
    unread = pending.load(T, "userA", Down())
    assert confirm.live(unread) is None and pending._COLL == real
    pending.save(T, "userA", brain_db, None, unread)
    assert _stored(brain_db)["steps"][0]["tool"] == "list_delete"


def test_a_question_asked_again_is_saved_and_the_third_time_let_go(brain_db):  # noqa: F811
    pending.save(T, "userA", brain_db, _held(), None)
    for left in (True, False):
        _turn(brain_db, "شو الطقس", pending.load(T, "userA", brain_db), ScriptedModel(text_reply("مشمس")))
        assert (_stored(brain_db) is not None) is left

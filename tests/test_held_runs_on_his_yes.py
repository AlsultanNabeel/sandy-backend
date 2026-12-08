"""A held step runs only on his own yes, heard (8 Dec 2026: on the app's call «delete the expenses
table» dropped the table one second after the question, with no word from him: the live model
called the held tool again, then `confirm` for him). On the call the yes is read from his words
heard since the question, never from what the live model passes; in the chat it is read from his
next message, and a tool called again is held again, never run. In both languages."""
from __future__ import annotations

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.blocks import tables
from app.brain import lang, loop, voice
from app.utils.user_profiles import active_user_profile_context

ON = '{"tables": ["userA"]}'
DROP = {"table": "المصاريف", "drop_table": True}
ASKED = {"ar": "احذفي جدول المصاريف", "en": "delete the expenses table"}
YES = {"ar": "اه", "en": "yes"}


@pytest.fixture
def expenses(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", ON)
    with active_user_profile_context(A):
        t = tables.create("المصاريف", [{"name": "البند", "type": "text"},
                                       {"name": "المبلغ", "type": "number"}])
        tables.add_rows(t, [[{"field": "البند", "value": "صيدلية"}, {"field": "المبلغ", "value": "75"}]])
    return t["id"]


def _there() -> bool:
    with active_user_profile_context(A):
        return bool(tables.all_tables())


@pytest.mark.parametrize("language", ["ar", "en"])
def test_on_the_call_a_held_drop_called_again_never_runs(expenses, language):
    asked = ASKED[language]
    with active_user_profile_context(A), lang.using(language):
        first = voice.dispatch("table_change", DROP, "userA", heard=asked)
        again = voice.dispatch("table_change", DROP, "userA", heard=asked)
        assert first.get("ok") is not True and again.get("ok") is not True and _there()
        # The live model says yes for him, with no new word of his: nothing runs.
        out = voice.dispatch("confirm", {}, "userA", heard=asked)
        assert out["ok"] is False and _there()
        assert lang.PHRASES["voice_not_answered"][language].split("{")[0].strip() in out["reply"]
        # His own yes, heard after the question, runs it.
        done = voice.dispatch("confirm", {}, "userA", heard=YES[language])
        assert done["ok"] and not _there()


def test_on_the_call_his_yes_in_the_same_turn_after_the_question_counts(expenses):
    with active_user_profile_context(A):
        voice.dispatch("table_change", DROP, "userA", heard=ASKED["ar"])
        assert voice.dispatch("confirm", {}, "userA", heard=ASKED["ar"] + " اه")["ok"]
        assert not _there()


def test_on_the_call_his_no_is_read_from_his_words_whatever_the_model_passes(expenses):
    with active_user_profile_context(A):
        voice.dispatch("table_change", DROP, "userA", heard=ASKED["ar"])
        out = voice.dispatch("confirm", {"answer": "اه"}, "userA", heard="لا خليه")
        assert out.get("ok") is not True and _there()
        # The question is let go: a later yes finds nothing held.
        assert voice.dispatch("confirm", {}, "userA", heard="اه")["reply"] == \
            lang.PHRASES["voice_nothing_held"]["ar"]
        assert _there()


@pytest.mark.parametrize("language", ["ar", "en"])
def test_in_the_chat_a_held_drop_called_again_is_held_never_run(expenses, language):
    model = ScriptedModel(tools_reply(call("table_change", **DROP)),
                          tools_reply(call("table_change", **DROP)), text_reply("."))
    with active_user_profile_context(A):
        state = loop.run_turn(ASKED[language], user_id="userA", chat_id="userA", source="web",
                              complete=model)
        assert state["pending_state"] and _there()
        # His next message is no answer and the model calls it again: held again, not run.
        other = "شو في عندي؟" if language == "ar" else "what do I have?"
        state = loop.run_turn(other, user_id="userA", chat_id="userA", source="web",
                              pending_state=state["pending_state"],
                              complete=ScriptedModel(tools_reply(call("table_change", **DROP)),
                                                     text_reply(".")))
        assert state["pending_state"] and _there()
        loop.run_turn(YES[language], user_id="userA", chat_id="userA", source="web",
                      pending_state=state["pending_state"], complete=ScriptedModel(text_reply("")))
        assert not _there()

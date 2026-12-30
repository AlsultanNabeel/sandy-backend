"""The server's own sentences are said in the user's dialect (`lang_dialects`): no key, slot or
line is lost in any, English stays as it was, and a yes in his own words is read as one."""
from __future__ import annotations

import string

import pytest
from accounts import agreed
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app.brain import confirm, lang, lang_dialects, loop, persona
from app.brain.persona import DEFAULT_DIALECT, DIALECT_PRESETS
from app.features import users_store
from app.utils.user_profiles import active_user_profile_context

OTHERS = sorted(set(DIALECT_PRESETS) - {DEFAULT_DIALECT})


@pytest.fixture()
def users(brain_db):  # noqa: F811
    brain_db["sandy_users"].insert_many([agreed(_id="userA"), agreed(_id="userB")])
    return brain_db


def _slots(text):
    return sorted(f for _, f, _, _ in string.Formatter().parse(text) if f)


@pytest.mark.parametrize("dialect", OTHERS)
def test_a_dialect_keeps_every_key_slot_and_line_of_the_sentences_it_says_otherwise(dialect):
    own = lang_dialects.words(dialect)
    assert own["phrases"]
    for key, text in own["phrases"].items():
        base = lang.PHRASES[key]["ar"]
        assert _slots(text) == _slots(base), key
        assert text.count("\n") == base.count("\n"), key
        assert (text[:1] == " ", text[-1:] == " ") == (base[:1] == " ", base[-1:] == " "), key
        assert text != base, key
    assert len(own.get("months", lang.MONTHS["ar"])) == 12 and len(own.get("parts_of_day", "abc")) == 3
    assert all(len(forms) == 4 for forms in own.get("counted", {}).values())


def test_the_default_dialect_has_no_file_of_its_own():
    assert lang_dialects.words(DEFAULT_DIALECT) == {}


def test_the_same_sentence_in_each_dialect_and_in_english(users):
    said = {}
    for dialect in DIALECT_PRESETS:
        users_store.set_persona("userA", dialect=dialect)
        with active_user_profile_context(A), lang.using("ar"):
            said[dialect] = lang.say("not_found")
        with active_user_profile_context(A), lang.using("en"):
            assert lang.say("not_found") == lang.PHRASES["not_found"]["en"]
    assert said["palestinian"] == lang.PHRASES["not_found"]["ar"]
    assert len(set(said.values())) >= len(DIALECT_PRESETS) - 1, "Levantine and Gulf may share one"


def test_what_is_pushed_is_in_the_dialect_of_whoever_gets_it(users):
    users_store.set_persona("userB", dialect="egyptian")
    with lang.speaking_to("userB"):
        assert lang.say("day_tomorrow") == "بكرة" and lang.month(12) == "ديسمبر"
        assert lang.counted(2, "minute") == "دقيقتين" and lang.clock(18, 0) == "٦ مساءً"
        with lang.using("ar"):          # a line inside it is still to him
            assert lang.say("day_tomorrow") == "بكرة"
    with lang.speaking_to("userA"):
        assert lang.say("day_tomorrow") == "بكرا" and lang.clock(18, 0) == "٦ المسا"


def test_a_dialect_changed_in_a_turn_holds_from_the_next_sentence_of_it(users):
    from app.brain.tools_settings import settings
    from app.brain.ctx import TurnCtx
    with active_user_profile_context(A), lang.using("ar"):
        assert lang.say("something") == "إشي"
        assert settings({"action": "set", "dialect": "gulf"}, TurnCtx(user_id="userA"))["ok"]
        assert lang.say("something") == "شي"


def test_the_ready_sentence_of_a_turn_is_in_his_dialect(users):
    users_store.set_persona("userA", dialect="maghrebi")

    class Down:
        def __call__(self, messages, specs, on_text=None):
            return None
    with active_user_profile_context(A):
        said = loop.run_turn("زيدي الحليب", user_id="userA", chat_id="userA", complete=Down())
    assert said["final_response"] == lang_dialects.phrase("maghrebi", "no_answer_now")


def test_her_line_no_longer_calls_the_tools_sentences_palestinian(users):
    users_store.set_persona("userA", dialect="egyptian")
    assert "فلسطينية:" not in persona.dialect_line("userA")


@pytest.mark.parametrize("dialect,yes", [("egyptian", "أيوه"), ("gulf", "إيه"), ("maghrebi", "آه"), ("maghrebi", "واخا"),
                                         ("levantine", "إي")])
def test_his_yes_and_the_buttons_are_read_as_one(users, dialect, yes):
    users_store.set_persona("userA", dialect=dialect)
    with active_user_profile_context(A), lang.using("ar"):
        held = {"summary": lang.say("held_delete", names="الحليب")}
        for word in (yes, lang.say("part_yes"), lang.say("hub_said_yes")):
            assert confirm.read(word, held) == ("yes", False), word
        for word in (lang.say("part_no"), lang.say("hub_said_no")):
            assert confirm.read(word, held)[0] == "no", word


def test_a_yes_that_opens_a_longer_reply(users):
    users_store.set_persona("userA", dialect="gulf")
    with active_user_profile_context(A), lang.using("ar"):
        assert confirm.read("إيه وأضيفي خبز", {"summary": "تحذف الحليب"}) == ("yes", True)
        assert confirm.read("إيه؟ وش بتحذفين", {"summary": "تحذف الحليب"})[0] == "other"
    users_store.set_persona("userA", dialect="egyptian")
    with active_user_profile_context(A), lang.using("ar"):
        assert confirm.read("إيه ده", {"summary": "تحذف الحليب"})[0] != "yes"


@pytest.mark.parametrize("dialect", OTHERS)
@pytest.mark.parametrize("key,said", [("fill_summary", ("ابعتيه", "أرسليه", "صيفطيه")), ("receipt_again", ("سجّليها",)),
                                      ("held_delete", ("احذفيها", "امسحيها"))])
def test_a_question_in_a_dialect_still_takes_its_own_verb(users, dialect, key, said):
    text = lang_dialects.phrase(dialect, key) or lang.PHRASES[key]["ar"]
    held = {"summary": text}
    assert any(confirm.read(word, held) == ("yes", False) for word in said), text


def test_every_signed_in_answer_says_his_dialect_and_a_change_is_in_its_own_answer(users, monkeypatch):
    from pymongo.errors import PyMongoError

    from app.api.auth_handlers import DIALECT_HEADER, make_token
    from app.api.server import create_app
    http = create_app().test_client()
    mine = {"Authorization": f"Bearer {make_token('user', user_id='userA')}"}
    assert http.get("/api/persona", headers=mine).headers[DIALECT_HEADER] == "palestinian"
    assert http.post("/api/persona", json={"dialect": "gulf"}, headers=mine).headers[DIALECT_HEADER] == "gulf"
    users_store.set_persona("userA", dialect="maghrebi")        # as she does when he asks in words
    assert http.get("/api/persona", headers=mine).headers[DIALECT_HEADER] == "maghrebi"

    def down(user_id):
        raise PyMongoError("down")
    monkeypatch.setattr(users_store, "get_persona", down)
    with active_user_profile_context(A):
        assert persona.dialect_read("userA") is None and persona.dialect_of("userA") == DEFAULT_DIALECT

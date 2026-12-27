"""The people he talks about (phase nine, `features/people_store`, `brain/tools_people`): one row a
person whatever the spelling, two of one name ask which, sealed, his own, brought up only when
named, forgotten at once with «تراجعي», gone with his account. In both languages."""
from __future__ import annotations

import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, call, system_of, text_reply, tools_reply  # noqa: F401

from app.blocks import changes
from app.brain import context, lang, loop, tools
from app.brain.ctx import TurnCtx
from app.features import people_store as P
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"people": ["userA", "userB"]}')
    P.init_people_store(brain_db)
    return brain_db


def _run(tool, /, profile=A, language="ar", turn="t1", **args):
    with active_user_profile_context(profile), lang.using(language), changes.recording(turn):
        return tools.execute(tool, args, TurnCtx(user_id=profile["chat_id"], turn_id=turn))


@pytest.mark.parametrize("language", ["ar", "en"])
def test_saved_at_once_in_the_codes_words(on, language):
    out = _run("person_note", language=language, name="أحمد", relation="أخوه", work="مدير مشاريع")
    with lang.using(language):
        assert out["ok"] and out["reply"].startswith(lang.say("person_saved", name="أحمد",
                                                              what="أخوه" + lang.say("sep") + "مدير مشاريع"))
        assert out["reply"].endswith(lang.say("undo_hint"))


def test_one_person_whatever_the_spelling(on):
    _run("person_note", name="أحمد", relation="أخوه")
    _run("person_note", name="احمد", work="مدير مشاريع")
    with active_user_profile_context(A):
        people = P.listed()
    assert len(people) == 1 and people[0]["work"] == "مدير مشاريع" and people[0]["mentions"] == 2


def test_two_of_one_name_ask_which(on):
    with active_user_profile_context(A):
        P._coll().insert_many([
            {"_id": "p1", "name": P._seal("سامي"), "key": P.match_key("سامي"), "aka": [],
             "relation": P._seal("زميله"), "work": "", "notes": [], "mentions": 1},
            {"_id": "p2", "name": P._seal("سامي"), "key": P.match_key("سامي"), "aka": [],
             "relation": P._seal("ابن عمه"), "work": "", "notes": [], "mentions": 1}])
    out = _run("person_note", name="سامي", talked_about="رجع من السفر")
    assert out.get("needs_choice") and {c["id"] for c in out["candidates"]} == {"p1", "p2"}
    picked = _run("person_note", name="سامي", talked_about="رجع من السفر", ids=["p2"])
    assert picked["ok"] and picked["id"] == "p2"


def test_the_words_are_sealed(on, monkeypatch):
    from app.utils import ltm_crypto
    monkeypatch.setattr(ltm_crypto, "encrypt_field", lambda v: f"SEALED:{v}")
    monkeypatch.setattr(ltm_crypto, "decrypt_field", lambda v: v.removeprefix("SEALED:"))
    _run("person_note", name="أحمد", relation="أخوه", work="مدير", note="بيحب القهوة", talked_about="الشغل")
    row = on.sandy_people.find_one()
    for part in (row["name"], row["relation"], row["work"], row["notes"][0], row["last"]["about"]):
        assert part.startswith("SEALED:")


def test_his_own_only(on):
    _run("person_note", name="أحمد", relation="أخوه")
    assert not _run("person_recall", profile=B, name="أحمد")["ok"]
    with active_user_profile_context(B):
        assert context.people_block("بدي أحكي مع أحمد") == ""


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_note_said_again_is_kept_once(on, language):
    """A birthday told three times showed three times in his file: one note, on write and on
    read, the same note the file, the list, the prompt and person_recall all read."""
    for said in ("عيد ميلاده ٣ أيار", "عيد ميلاده 3 أيار", " عيد  ميلاده ٣ أيار "):
        assert _run("person_note", language=language, name="أحمد", note=said)["ok"]
    _run("person_note", language=language, name="أحمد", note="بيحب القهوة")
    assert len(on.sandy_people.find_one()["notes"]) == 2
    with active_user_profile_context(A):
        assert P.listed()[0]["notes"] == ["عيد ميلاده ٣ أيار", "بيحب القهوة"]
    recalled = _run("person_recall", language=language, name="أحمد")["person"]["notes"]
    assert recalled == ["عيد ميلاده ٣ أيار", "بيحب القهوة"]


def test_notes_kept_twice_before_read_once_and_cleaned_by_an_edit(on):
    """A row from before the fix, with the note three times: read once, and his edit keeps it once."""
    _run("person_note", name="أحمد")
    on.sandy_people.update_one({}, {"$set": {"notes": [P._seal("عيد ميلاده ٣ أيار")] * 3}})
    with active_user_profile_context(A):
        person = P.listed()[0]
        assert person["notes"] == ["عيد ميلاده ٣ أيار"]
        assert P.edit(person["id"], {"notes": ["عيد ميلاده ٣ أيار"] * 2 + ["جديد"]})["notes"] == [
            "عيد ميلاده ٣ أيار", "جديد"]
    assert len(on.sandy_people.find_one()["notes"]) == 2


def test_the_block_only_when_named(on):
    _run("person_note", name="أحمد", relation="أخوه", talked_about="الشغل الجديد")
    with active_user_profile_context(A):
        assert context.people_block("شو الطقس؟") == ""
        block = context.people_block("بدي أحكي مع احمد بكرا")
    assert "أحمد (أخوه)" in block and "الشغل الجديد" in block


def test_forget_is_at_once_and_undo_brings_it_back(on):
    _run("person_note", name="أحمد", relation="أخوه")
    out = _run("person_forget", turn="t2", name="أحمد")
    assert out["ok"] and out["reply"].endswith(lang.say("undo_hint"))
    with active_user_profile_context(A):
        assert P.find("أحمد") == []
    _run("undo", turn="t3")
    with active_user_profile_context(A):
        assert [p["relation"] for p in P.find("أحمد")] == ["أخوه"]


def test_a_tasks_words_never_save_a_person(on):
    """Only his own words reach `person_note`: a task's run offers its read tools alone."""
    from app.blocks import tasks
    assert not set(tools_people_names()) & set(tasks.ALLOWED)


def tools_people_names():
    from app.brain import tools_people
    return tools_people.NAMES


def test_off_without_the_switch(on, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    assert "person_note" not in [t["function"]["name"] for t in tools.openai_tools("userA")]
    assert not _run("person_note", name="أحمد")["ok"]


def test_the_api_is_his_own(on, monkeypatch):
    from flask import Flask

    from app.api import people_api
    _run("person_note", name="أحمد", relation="أخوه")
    with active_user_profile_context(A):
        pid = P.listed()[0]["id"]
    app = Flask(__name__)
    monkeypatch.setattr("app.api._common.require_tenant", lambda f: f)
    people_api.register_people_api(app)
    with app.test_request_context(json={"work": "مهندس"}):
        with active_user_profile_context(B):
            assert app.view_functions["api_person"](claims={"user_id": "userB"}, person_id=pid)[1] == 404
            assert app.view_functions["api_person_edit"](claims={"user_id": "userB"}, person_id=pid)[1] == 404
        with active_user_profile_context(A):
            body, status = app.view_functions["api_person_edit"](claims={"user_id": "userA"}, person_id=pid)
            assert status == 200 and body.get_json()["person"]["work"] == "مهندس"


@pytest.mark.parametrize("language", ["ar", "en"])
def test_the_api_add_of_a_name_two_people_have_is_a_409_in_his_language(on, monkeypatch, language):
    from flask import Flask

    from app.api import people_api
    with active_user_profile_context(A):
        P._coll().insert_many([
            {"_id": f"p{n}", "name": P._seal("سامي"), "key": P.match_key("سامي"), "aka": [],
             "relation": "", "work": "", "notes": [], "mentions": 1} for n in (1, 2)])
    app = Flask(__name__)
    monkeypatch.setattr("app.api._common.require_tenant", lambda f: f)
    people_api.register_people_api(app)
    with app.test_request_context(json={"name": "سامي", "note": "رجع من السفر"}):
        with active_user_profile_context(A), lang.using(language):
            body, status = app.view_functions["api_person_add"](claims={"user_id": "userA"})
            assert status == 409 and body.get_json() == {"error": "ambiguous",
                                                         "message": lang.say("person_ambiguous")}


def test_the_chat_turn_names_him(on):
    _run("person_note", name="أحمد", relation="أخوه")
    model = ScriptedModel(text_reply("سلّملي عليه"))
    with active_user_profile_context(A):
        loop.run_turn("بدي أحكي مع أحمد بكرا", user_id="userA", chat_id="userA",
                      complete=model)
    assert "أحمد (أخوه)" in system_of(model.seen[0])


def test_two_changes_in_one_millisecond_keep_their_order(on, monkeypatch):
    """`_id` is random: with `at` tied, `recent` came back either way round."""
    from app.blocks import _base, changes
    stamp = _base.now()
    monkeypatch.setattr(_base, "now", lambda: stamp)
    with active_user_profile_context(A), changes.recording("t9"):
        for i in range(12):
            changes.keep({"op": "created", "coll": "items", "id": f"row{i}", "before": None, "text": f"n{i}"})
        got = [c["row"] for c in changes.of_turn("t9")]
    assert got == [f"row{i}" for i in range(11, -1, -1)]


@pytest.mark.parametrize("message, there", [
    ("مين محمود؟", True), ("محمود، جاري", True), ("احكيلي عن محمود.", True), ("«محمود»!", True),
    ("شو جبت لمحمود؟", True), ("who is Sara?", True), ("Sara's birthday", True), ("Sara’s birthday", True),
    ("وين ابو سامي الكبير؟", True), ("شو الأخبار؟", False)])
def test_a_mark_or_a_letter_beside_a_name_never_hides_him(on, message, there):
    for name in ("محمود", "Sara", "أبو سامي الكبير"):
        _run("person_note", name=name, relation="حدا")
    with active_user_profile_context(A):
        assert bool(P.mentioned(message)) == there


def test_a_second_person_with_a_name_he_has_does_not_replace_the_first(on, monkeypatch):
    from flask import Flask

    from app.api import people_api
    _run("person_note", name="محمود", relation="زميله")
    asked = _run("person_note", name="محمود", relation="جاره")
    assert asked["needs_choice"] and [c["id"] for c in asked["candidates"]][1:] == [P.ANOTHER]
    assert _run("person_note", name="محمود", relation="زميلي بالشغل")["ok"]      # the same one, with more
    changed = _run("person_note", name="محمود", relation="مديره", ids=[asked["candidates"][0]["id"]])
    assert changed["ok"]
    assert _run("person_note", name="محمود", relation="جاره", ids=[P.ANOTHER])["ok"]
    app = Flask(__name__)
    monkeypatch.setattr("app.api._common.require_tenant", lambda f: f)
    people_api.register_people_api(app)
    with app.test_request_context(json={"name": "محمود", "relation": "ابن خالته"}), active_user_profile_context(A):
        assert app.view_functions["api_person_add"](claims={"user_id": "userA"})[1] == 201
        assert {p["relation"] for p in P.listed()} == {"مديره", "جاره", "ابن خالته"}


def test_the_same_new_person_twice_at_once_is_one(on, monkeypatch):
    import threading
    import time
    looked = P.find
    monkeypatch.setattr(P, "find", lambda name: (looked(name), time.sleep(0.05))[0])
    both = [threading.Thread(target=_run, args=("person_note",), kwargs={"name": "علي"}) for _ in range(2)]
    [t.start() for t in both]
    [t.join() for t in both]
    with active_user_profile_context(A):
        assert len(P.listed()) == 1


def test_one_note_is_forgotten_and_he_stays(on):
    for note in ("بيحب القهوة", "عيد ميلاده ٣ أيار"):
        _run("person_note", name="أبو سامي", note=note)
    assert _run("person_forget", name="ابو سامي", note="السيارة")["ok"] is False
    out = _run("person_forget", name="ابو سامي", note="القهوة", turn="t9")
    with active_user_profile_context(A):
        assert out["ok"] and "بيحب القهوة" in out["reply"] and P.listed()[0]["notes"] == ["عيد ميلاده ٣ أيار"]

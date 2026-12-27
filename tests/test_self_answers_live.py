"""His three questions of 25 Dec 2026, in his own words, typos included, with the robot off: each
is answered from her live state whatever the model writes (`brain/self_answer.py`)."""
from __future__ import annotations

import pytest
from brain_fakes import A, ScriptedModel, brain_db, system_of, text_reply  # noqa: F401 (fixture)
from test_boards_api import _h, _stock, c  # noqa: F401 (fixture)
from test_self_state import did, key, robot  # noqa: F401 (fixture)

from app.brain import honesty, lang, loop, model, responses, router, self_answer as SA
from app.utils.user_profiles import active_user_profile_context

PARTS, CAN, LAST = "شو قطعك وشغالين؟", "وشو بتقدري تعملي", "شو اهر شي عملتيه وزبط؟"


def turn(message, *said):
    scripted = ScriptedModel(*[text_reply(s) for s in said])
    with active_user_profile_context(A):
        out = loop.run_turn(message, user_id="userA", chat_id="userA", complete=scripted)
    return out["final_response"], scripted


@pytest.mark.parametrize("message, which", [
    (PARTS, "parts"), ("شو قطعك، وشغالين؟", "parts"), ("شو قطكع؟", "parts"), ("مايكك شغال؟", "parts"),
    ("الروبوت شغال؟", "parts"), ("في إشي خربان عندك؟", "parts"), ("احكيلي عن قطعك", "parts"),
    ("is your mic working?", "parts"), ("what are your parts", "parts"),
    ("أي نسخة عندك؟", "parts"), ("شو نسختك؟", "parts"), ("قديش الواي فاي؟", "parts"), ("الريموت تبعك شغال منيح؟", "parts"),
    ("في إشي خربان؟", "parts"), ("what version are you?", "parts"), ("how is your wifi?", "parts"),
    ("شو اخر اشي زبطتيه؟", "actions"),
    (CAN, "abilities"), ("شو بتقدري تعملي؟", "abilities"), ("شو بتقدي تعملي", "abilities"),
    ("شو قدراتك؟", "abilities"), ("what can you do?", "abilities"),
    (LAST, "actions"), ("شو آخر إشي عملتيه، وزبط؟", "actions"), ("شو اخر شي عملتي", "actions"),
    ("شو آخر شي عملته؟", "actions"), ("شو اخر شي عمتليه؟", "actions"), ("زبط اللي طلبته منك؟", "actions"),
    ("ليش ما زبط؟", "actions"), ("ضفتي الحليب؟", "actions"), ("did it work?", "actions"),
    ("what was the last thing you did?", "actions"), ("why didn't you add it", "actions"),
    ("شو قطعك وشو آخر إشي عملتيه؟", "overview"), ("احكيلي عن حالك", "overview"),
    ("tell me about yourself", "overview")])
def test_a_question_about_her_is_known_by_its_words(message, which):
    assert SA.about(message) == which


@pytest.mark.parametrize("message", [
    "مرحبا", "كيف حالك؟", "صباح الخير", "ضيفي حليب", "شو الطقس بكرا؟", "شغلي الضو", "شو عملت اليوم برأيك؟",
    "كيف عيلتي؟", "شو كلمة سر الواي فاي؟", "ضيفي ريموت على القائمة", "في إشي لازم أشتريه؟", "عملت قهوة وطلعت زاكية", "بتقدري تحجزيلي فندق؟", "حركي راسك", "add milk", "did you sleep well?",
    "what can I do about my back pain?", "", "شو قطعك؟ " + "كلام " * 100])
def test_other_talk_is_not(message):
    assert SA.about(message) is None


def test_her_parts_with_the_robot_off_are_never_called_working(brain_db):  # noqa: F811
    robot(brain_db, seen_ago=600)
    text, asked = turn(PARTS, "صباح الخير يا نبيل! اليوم كل القطع شغالة وما في أي مشاكل.")
    assert "مش واصل" in text and "كل القطع شغالة" not in text and "صباح" not in text
    assert '"unreachable"' in system_of(asked.seen[0])
    # What is true is hers to say, in her own words.
    true = "الروبوت مش واصل هلّق، فما بعرف إذا قطعي شغالة. الشات شغال."
    assert turn(PARTS, true)[0] == true


def test_a_part_that_is_not_fine_is_not_said_to_be(brain_db):  # noqa: F811
    robot(brain_db, faults={"neck": "neck_off"})
    assert "neck_off" in turn(PARTS, "كل قطعي شغالة تمام.")[0]
    assert "neck_off" in turn("are your parts working?", "All my parts are working fine.")[0]
    fine = "الشاشة شغالة، بس الرقبة فيها عطل."
    assert turn(PARTS, fine)[0] == fine


def test_no_robot_has_no_working_parts(brain_db):  # noqa: F811
    with lang.using("ar"):
        none = lang.say("self_robot_not_paired")
    assert turn(PARTS, "كل القطع شغالة.")[0] == none


def test_parts_called_working_unasked_are_read_too(brain_db):  # noqa: F811
    robot(brain_db, seen_ago=600)
    assert "مش واصل" in turn("طمنيني", "ما تقلق، كل قطعي شغالة.")[0]
    assert turn("ركبت القطع بالمشروع", "حلو! إذا كل القطع شغالة بنكمل.")[0] == "حلو! إذا كل القطع شغالة بنكمل."


def test_the_last_thing_she_did_is_an_answer_not_a_false_claim(brain_db):  # noqa: F811
    did("schedule", {"ok": True, "reply": "بذكّرك بالباص"}, ago=600)
    did("undo", {"ok": True, "reply": "رجّعت المصاريف"}, ago=3)
    said = "آخر إشي عملته إني لغيت مصروف الفاتورة، وزبط."
    text, asked = turn(LAST, said)
    assert text == said
    prompt = system_of(asked.seen[0])
    assert prompt.index("رجّعت المصاريف") < prompt.index("بذكّرك بالباص")


def test_a_claim_the_reading_does_not_hold_gives_the_reading(brain_db):  # noqa: F811
    did("web_search", {"ok": False, "reply": "رصيد خدمة البحث خلص."}, ago=3)
    text, _ = turn(LAST, "آخر إشي حذفت كل المهام.")
    assert "رصيد خدمة البحث خلص" in text and "حذفت" not in text
    with lang.using("ar"):
        assert text != lang.say("nothing_done")


def test_a_reading_backs_no_new_write(brain_db):  # noqa: F811
    assert honesty.unbacked("تم.", ["self_state"]) == {"done"}
    with lang.using("ar"):
        assert honesty.correct("حذفت الحليب.", [], []) == lang.say("nothing_done")


def test_no_model_leaves_an_error_not_a_half_done_turn(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        out = loop.run_turn(PARTS, user_id="userA", chat_id="userA", complete=lambda *a, **k: None)
    with lang.using("ar"):
        assert out["final_response"] == lang.say("no_answer_now")


@pytest.mark.parametrize("message", [PARTS, CAN, LAST, "زبط؟", "are you working?"])
def test_the_light_model_is_not_asked_about_her(brain_db, monkeypatch, message):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"responses_api": ["userA"]}')
    monkeypatch.setattr(model, "primary", lambda *a, **k: pytest.fail("the light model was asked"))
    monkeypatch.setattr(responses, "complete", lambda *a, **k: model.Reply(text="big"))
    assert router.for_user("userA", message)([], []).text == "big"


def test_the_undo_button_is_something_she_did(c):  # noqa: F811
    from app.features import self_state as S
    board = _stock()
    made = c.delete(f"/api/boards/{board['id']}", headers=_h()).get_json()["undo"]["turn"]
    assert c.post("/api/undo", json={"turn": made}, headers=_h()).status_code == 200
    with active_user_profile_context(A):
        last = S.actions(S.did("userA"), 1)[0]
    assert last["outcome"] == "done" and last["said"].startswith("رجّعته")


@pytest.mark.parametrize("text, message, hour, out", [
    ("صباح الخير يا نبيل!", PARTS, 16, "مسا الخير يا نبيل!"), ("صباح الخير!", PARTS, 9, "صباح الخير!"),
    ("صباح النور!", "صباح الخير", 16, "صباح النور!"), ("Good morning!", "hi", 14, "Good afternoon!"),
    ("Good morning!", "hi", 20, "Good evening!"), ("بكتبله صباح الخير؟", "x", 16, "بكتبله صباح الخير؟")])
def test_the_greeting_is_the_hours(text, message, hour, out):
    assert SA.greeting(text, message, hour) == out


def test_on_a_call_an_unread_answer_about_her_sends_her_to_read():
    assert "about=parts" in SA.voice_note(PARTS, [], "كل القطع شغالة", "ar")
    assert SA.voice_note(PARTS, ["self_state"], "الروبوت مش واصل") is None
    assert SA.voice_note(PARTS, [], "") is None and SA.voice_note("مرحبا", [], "أهلين") is None
    assert honesty.voice_correction("حذفت المصروف.", ["self_state", "undo"]) is None

"""A bulk change (more than five rows at once) waits for a yes, read by the Arabic yes/no
resolver; one row or a few named ones run at once (tests/test_brain_deletes.py)."""
from __future__ import annotations

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, system_of, text_reply, tools_reply  # noqa: F401

from app.blocks import entries, items
from app.brain import confirm, lang, loop, voice
from app.brain import pending as P
from app.utils.user_profiles import active_user_profile_context


def _turn(model, message, pending=None):
    with active_user_profile_context(A):
        return loop.run_turn(message, user_id="userA", chat_id="userA",
                             pending_state=pending, complete=model)


# Six rows at once: a bulk delete, the one kind that still asks.
BULK = {"list": "tasks", "match_text": "جيم", "all_matching": True}


def _ask_delete(ids):
    # The model has nothing to add: the reply is the question alone.
    model = ScriptedModel(tools_reply(call("list_delete", **BULK)), text_reply(""))
    state = _turn(model, "احذفي مهمة الجيم")
    # The model is told the delete waits and goes on; the question itself is ours.
    assert len(model.seen) == 2 and '"held": true' in model.seen[1][-1]["content"]
    return state


@pytest.fixture
def gym(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        return [items.add("tasks", f"جيم {n}") for n in range(6)]


def _exists(ids):
    """Every row is still there."""
    with active_user_profile_context(A):
        return all(items.get(i) is not None for i in ids)


def _gone(ids):
    with active_user_profile_context(A):
        return all(items.get(i) is None for i in ids)


def test_delete_asks_and_holds(gym):
    state = _ask_delete(gym)
    assert state["final_response"].startswith("متأكد إنك بدك تحذف «جيم 0»")
    assert state["pending_state"]["type"] == confirm.PENDING_TYPE
    assert _exists(gym)


@pytest.mark.parametrize("yes", ["اه صح", "آه", "اه 👍", "نعم", "تمام", "ok",
                                 "اه متأكد احذفيها يا ساندي", "خلص احذفيها", "مش مشكلة احذفي"])
def test_arabic_yes_runs_it_without_a_model_call(gym, yes):
    held = _ask_delete(gym)["pending_state"]
    model = ScriptedModel()
    state = _turn(model, yes, pending=held)
    assert model.seen == [] and state["pending_state"] is None
    assert "حذفت" in state["final_response"]
    assert _gone(gym)


@pytest.mark.parametrize("no", ["لا", "لأ", "بلاش", "الغيها", "اه بس لا", "خلص", "لا تحذفها"])
def test_arabic_no_cancels(gym, no):
    held = _ask_delete(gym)["pending_state"]
    state = _turn(ScriptedModel(), no, pending=held)
    assert state["final_response"] == lang.PHRASES["cancelled"]["ar"]
    assert state["pending_state"] is None and _exists(gym)


def test_a_yes_with_more_runs_it_and_hands_the_rest_to_the_model(gym):
    held = _ask_delete(gym)["pending_state"]
    model = ScriptedModel(tools_reply(call("list_add", list="shopping", text="خبز")))
    state = _turn(model, "اه وضيفي خبز", pending=held)
    assert _gone(gym)
    assert "حذفت" in system_of(model.seen[0])          # told what the yes already did
    assert state["final_response"].startswith("حذفت «جيم 0»")
    with active_user_profile_context(A):
        assert [i["text"] for i in items.list_items("shopping")] == ["خبز"]


def test_a_no_with_more_hands_the_rest_to_the_model(gym):
    held = _ask_delete(gym)["pending_state"]
    model = ScriptedModel(tools_reply(call("list_update", id=gym[0], done=True)))
    state = _turn(model, "لا، بس خلّصيها", pending=held)
    assert "قال لأ" in system_of(model.seen[0])
    assert not state["final_response"].startswith(lang.PHRASES["cancelled"]["ar"])
    with active_user_profile_context(A):
        assert items.get(gym[0])["done"]


@pytest.mark.parametrize("request_", ["اعملي تذكير بكرا الساعة 5", "كمّلي القصة",
                                      "امشي معي بالخطة", "شيلي الحليب من القائمة"])
def test_a_new_request_that_opens_with_a_verb_drops_the_hold_and_goes_to_the_model(gym, request_):
    # The opening verb is not a yes: nothing is deleted, the hold goes, the model answers.
    held = _ask_delete(gym)["pending_state"]
    model = ScriptedModel(text_reply("تمام"))
    state = _turn(model, request_, pending=held)
    assert _exists(gym)
    assert state["pending_state"] is None
    assert model.seen and "فانلغى وما انعمل" in system_of(model.seen[0])
    assert state["final_response"] == f"{confirm.dropped(held['summary'])}\nتمام"


@pytest.mark.parametrize("yes", ["اه", "احذفها", "احذفيها", "نفذي"])
def test_a_yes_or_a_verb_alone_still_runs_it(gym, yes):
    held = _ask_delete(gym)["pending_state"]
    model = ScriptedModel()
    state = _turn(model, yes, pending=held)
    assert model.seen == [] and state["pending_state"] is None
    assert _gone(gym)


def test_voice_a_new_request_drops_the_hold(gym):
    with active_user_profile_context(A):
        voice.dispatch("list_delete", BULK, "userA")
        out = voice.dispatch("confirm", {}, "userA", heard="اعملي تذكير بكرا الساعة 5")
        assert out["reply"].startswith("[لم يُنفَّذ]") and "نفّذيه هلأ" in out["reply"]
        assert "ما في إشي" in voice.dispatch("confirm", {}, "userA", heard="اه")["reply"]
    assert _exists(gym)


def test_a_yes_deletes_the_newest_row_that_was_asked_about_not_one_logged_since(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        asked = entries.add("expense", "قهوة", {"amount": 5})
    model = ScriptedModel(tools_reply(call("log_delete", kind="expense")),
                          text_reply(""))
    held = _turn(model, "احذفي آخر مصروف")["pending_state"]
    with active_user_profile_context(A):
        since = entries.add("expense", "غدا", {"amount": 40})
    _turn(ScriptedModel(), "اه", pending=held)
    with active_user_profile_context(A):
        assert entries.get(asked) is None and entries.get(since) is not None


def test_a_yes_deletes_only_the_rows_the_question_named(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        named = [items.add("tasks", "تمرين جيم الصبح"), items.add("tasks", "تمرين جيم المسا")]
    model = ScriptedModel(tools_reply(call("list_delete", list="tasks", match_text="تمرين جيم",
                                           all_matching=True)), text_reply(""))
    held = _turn(model, "احذفي كل مهام الجيم")["pending_state"]
    with active_user_profile_context(A):
        since = items.add("tasks", "تمرين جيم الجمعة")
    _turn(ScriptedModel(), "اه", pending=held)
    with active_user_profile_context(A):
        assert [items.get(i) for i in named] == [None, None]
        assert items.get(since) is not None


def test_a_yes_on_a_row_gone_since_says_so(gym):
    held = _ask_delete(gym)["pending_state"]
    with active_user_profile_context(A):
        for i in gym:
            items.delete(i)
    state = _turn(ScriptedModel(), "اه", pending=held)
    assert "ما لقيت اللي سألتك عنه" in state["final_response"]


def test_an_unclear_answer_is_answered_and_asked_once_more_then_let_go(gym):
    held = _ask_delete(gym)["pending_state"]
    state = _turn(ScriptedModel(text_reply("الجو حلو اليوم")), "كيف الطقس؟", pending=held)
    assert state["final_response"].startswith("الجو حلو اليوم\nمتأكد إنك بدك تحذف")
    assert state["pending_state"]["asked_again"]
    state = _turn(ScriptedModel(text_reply("ههه")), "احكيلي نكتة", pending=state["pending_state"])
    assert state["pending_state"] is None and state["final_response"] == "ههه" and _exists(gym)


def _bulk(word):
    with active_user_profile_context(A):
        return [items.add("tasks", f"{word} {n}") for n in range(6)]


def _bulk_args(word):
    return {**BULK, "match_text": word}


def test_two_bulk_deletes_in_one_turn_wait_as_one_question(brain_db):  # noqa: F811
    a, b = _bulk("شغل"), _bulk("بيت")
    model = ScriptedModel(tools_reply(call("list_delete", cid="c1", **_bulk_args("شغل")),
                                      call("list_delete", cid="c2", **_bulk_args("بيت"))))
    state = _turn(model, "احذفي كل مهام الشغل والبيت")
    assert "«شغل 0»" in state["final_response"] and "«بيت 0»" in state["final_response"]
    _turn(ScriptedModel(), "اه", pending=state["pending_state"])
    assert _gone(a) and _gone(b)


def test_what_was_done_is_said_with_the_question_and_the_steps_after_it_run(gym):
    model = ScriptedModel(
        tools_reply(call("list_delete", **BULK)),
        tools_reply(call("list_add", list="tasks", text="روح عالمسبح")),
        text_reply("ضفت المسبح بداله."))
    state = _turn(model, "احذفي الجيم وحطي المسبح بداله")
    assert state["final_response"].startswith("ضفت المسبح بداله.\nمتأكد إنك بدك تحذف")
    with active_user_profile_context(A):
        assert "روح عالمسبح" in [i["text"] for i in items.list_items("tasks")]
    assert _exists(gym)


def test_an_expired_hold_is_ignored(gym):
    held = dict(_ask_delete(gym)["pending_state"], expires_at="2000-01-01T00:00:00+00:00")
    model = ScriptedModel(text_reply("شو قصدك؟"))
    state = _turn(model, "اه", pending=held)
    assert len(model.seen) == 1 and _exists(gym) and state["pending_state"] is None


def test_the_hold_round_trips_through_the_pending_store(gym, brain_db):  # noqa: F811
    held = _ask_delete(gym)["pending_state"]
    P.save("userA", "userA", brain_db, held, None)
    assert confirm.live(P.load("userA", "userA", brain_db))["steps"][0]["tool"] == "list_delete"


def test_voice_holds_then_confirm_tool_resolves_with_the_same_resolver(gym):
    with active_user_profile_context(A):
        out = voice.dispatch("list_delete", BULK, "userA")
        assert "متأكد" in out["reply"] and "ok" not in out
        assert _exists(gym)
        assert "مرة تانية" in voice.dispatch("confirm", {}, "userA", heard="يمكن")["reply"]
        assert _exists(gym)
        out = voice.dispatch("confirm", {}, "userA", heard="اه صح")
        assert out["ok"] and _gone(gym)
        assert "ما في إشي" in voice.dispatch("confirm", {}, "userA", heard="اه")["reply"]


def test_voice_cancel(gym):
    with active_user_profile_context(A):
        voice.dispatch("list_delete", BULK, "userA")
        out = voice.dispatch("confirm", {}, "userA", heard="لأ")
    assert out["reply"] == lang.PHRASES["cancelled"]["ar"] and _exists(gym)


def test_voice_marks_what_did_not_happen(brain_db):  # noqa: F811
    with active_user_profile_context(A):
        out = voice.dispatch("list_update", {"match_text": "ولا إشي", "done": True}, "userA")
    assert out["ok"] is False and out["reply"].startswith("[لم يُنفَّذ]")


def test_voice_lets_go_after_a_second_unclear_answer_like_chat(gym):
    with active_user_profile_context(A):
        voice.dispatch("list_delete", BULK, "userA")
        voice.dispatch("confirm", {}, "userA", heard="يمكن")
        out = voice.dispatch("confirm", {}, "userA", heard="يمكن بعدين")
        assert out["reply"].startswith("[لم يُنفَّذ]")
        assert "ما في إشي" in voice.dispatch("confirm", {}, "userA", heard="اه")["reply"]
    assert _exists(gym)


def test_voice_two_bulk_deletes_wait_as_one(brain_db):  # noqa: F811
    a, b = _bulk("شغل"), _bulk("بيت")
    with active_user_profile_context(A):
        voice.dispatch("list_delete", _bulk_args("شغل"), "userA")
        out = voice.dispatch("list_delete", _bulk_args("بيت"), "userA")
        assert "«شغل 0»" in out["reply"] and "«بيت 0»" in out["reply"]
        assert voice.dispatch("confirm", {}, "userA", heard="اه")["ok"]
    assert _gone(a) and _gone(b)


def test_voice_a_which_one_waits_behind_a_held_yes_instead_of_replacing_it(gym):
    with active_user_profile_context(A):
        items.add("tasks", "اتصل بأحمد")
        ahmad2 = items.add("tasks", "اتصل بأحمد الشغل")
        voice.dispatch("list_delete", BULK, "userA")
        out = voice.dispatch("list_delete", {"list": "tasks", "match_text": "أحمد"}, "userA")
        assert "متأكد إنك بدك تحذف" in out["reply"], "the held yes is still the question"
        out = voice.dispatch("confirm", {}, "userA", heard="اه")
        assert _gone(gym) and "أي وحدة" in out["reply"], "the «which one?» was dropped"
        out = voice.dispatch("confirm", {}, "userA", heard="التانية")
        # One row picked: it goes at once, with no second question.
        assert "حذفت «اتصل بأحمد الشغل»" in out["reply"] and items.get(ahmad2) is None
        assert "ما في إشي" in voice.dispatch("confirm", {}, "userA", heard="اه")["reply"]


@pytest.mark.parametrize("asks, yes", [
    ("أسجّل فاتورة كارفور", "اه سجليها"), ("أسجّل فاتورة كارفور", "سجليها"), ("أسجّل فاتورة كارفور", "يلا سجليها"),
    ("log the receipt", "yes log it"), ("تلغي 5 تذكيرات", "اه احذفيهم"), ("تلغي 5 تذكيرات", "اه امسحيهم"),
    ("أنشر «صباح الخير» على فيسبوك", "اه انشري"), ("أنشر «صباح الخير» على فيسبوك", "انشريه"),
    ("أبعت إيميل لسامي", "اه ابعتيله ياه"), ("أبعت إيميل لسامي", "اه ابعتي"), ("أفتح بلاغ", "اه افتحيها"),
    ("post it to Facebook", "yes post it"), ("أنقل الموعد", "انقليه"), ("أضيف موعد", "اه"), ("أفتح بلاغ", "يلا"),
])
def test_the_questions_own_verb_said_back_is_a_yes(asks, yes):
    assert confirm.read(yes, {"summary": asks, "steps": []})[0] == "yes"


@pytest.mark.parametrize("asks, said", [
    ("أنشر «صباح الخير» على فيسبوك", "نشرة الأخبار شو فيها"), ("أنشر «صباح الخير» على فيسبوك", "لا تنشريها"),
    ("أسجّل فاتورة", "ما تسجليها"), ("أسجّل فاتورة", "سجلي إني شربت مي"), ("تلغي 5 تذكيرات", "لا تلغيهم"),
    ("أفتح بلاغ", "يلا نغير العنوان"), ("post it to Facebook", "don't post it"),
])
def test_the_questions_verb_in_a_no_or_a_new_request_is_no_yes(asks, said):
    assert confirm.read(said, {"summary": asks, "steps": []})[0] != "yes"


def test_what_he_asks_for_instead_takes_the_questions_place(gym):
    others = _bulk("بيت")
    held = _ask_delete(gym)["pending_state"]
    model = ScriptedModel(tools_reply(call("list_delete", **_bulk_args("بيت"))), text_reply(""))
    state = _turn(model, "خليها بس مهام البيت", pending=held)
    assert state["final_response"].startswith("اعتبرتك ما بدك تحذف «جيم 0»")
    assert state["final_response"].count("متأكد إنك بدك") == 1 and "«بيت 0»" in state["final_response"]
    state = _turn(ScriptedModel(), "اه", pending=state["pending_state"])
    assert _gone(others) and _exists(gym) and state["pending_state"] is None


def test_voice_what_he_asks_for_in_a_later_turn_takes_the_questions_place(gym):
    others = _bulk("بيت")
    with active_user_profile_context(A):
        voice.dispatch("list_delete", BULK, "userA", turn="t1", heard="احذفي الجيم")
        out = voice.dispatch("list_delete", _bulk_args("بيت"), "userA", turn="t2", heard="لا خليها مهام البيت")
        assert "«بيت 0»" in out["reply"] and out["reply"].count("متأكد إنك") == 1
        assert voice.dispatch("confirm", {}, "userA", turn="t3", heard="آه")["ok"]
    assert _gone(others) and _exists(gym)


def test_voice_the_same_word_in_a_later_turn_is_a_new_answer(gym):
    with active_user_profile_context(A):
        voice.dispatch("list_delete", BULK, "userA", turn="t1", heard="آه")
        assert not voice.dispatch("confirm", {}, "userA", turn="t1", heard="آه").get("ok")
        assert voice.dispatch("confirm", {}, "userA", turn="t2", heard="آه")["ok"]
    assert _gone(gym)

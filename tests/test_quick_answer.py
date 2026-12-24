"""A plain add or a one-time reminder is answered in the tool's own sentence, with no second model
call (`brain/quick_answer.py`), and only when that sentence says all there is to say."""
from __future__ import annotations

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app import notify
from app.blocks import items
from app.brain import context, loop, quick_answer
from app.utils.user_profiles import active_user_profile_context

HERS = "كلامها هي"


def _turn(message, *calls, **kwargs):
    model = ScriptedModel(tools_reply(*calls), text_reply(HERS))
    with active_user_profile_context(A):
        state = loop.run_turn(message, user_id="userA", chat_id="userA", complete=model, **kwargs)
    return state["final_response"], len(model.seen)


@pytest.mark.parametrize("message, made, said", [
    ("ضيفي حليب", call("list_add", list="shopping", text="حليب"), "ضفت «حليب» ✅"),
    ("add milk", call("list_add", list="shopping", text="milk"), "Added «milk» ✅"),
    ("ذكّريني بالدوا بعد ساعة", call("schedule", kind="reminder", text="الدوا", in_minutes=60), "بذكّرك «الدوا»"),
    # A blank the model filled in is nothing set.
    ("ضيفي خبز", call("list_add", list="shopping", text="خبز", due="", qty=None), "ضفت «خبز» ✅"),
])
def test_a_plain_add_or_reminder_is_one_model_call(brain_db, message, made, said):  # noqa: F811
    reply, asked = _turn(message, made)
    assert said in reply and asked == 1


def test_several_items_of_one_request_are_each_said(brain_db):  # noqa: F811
    reply, asked = _turn("ضيفي حليب خبز", call("list_add", "c1", list="shopping", text="حليب"),
                         call("list_add", "c2", list="shopping", text="خبز"))
    assert "«حليب»" in reply and "«خبز»" in reply and asked == 1


@pytest.mark.parametrize("message, made", [
    # More may be left to do, or something was asked.
    ("ضيفي حليب وذكّريني بكرا", call("list_add", list="shopping", text="حليب")),
    ("add milk and make a page", call("list_add", list="shopping", text="milk")),
    ("ضيفي حليب شو ناقصني؟", call("list_add", list="shopping", text="حليب")),
    ("ضيفي حليب\nاعمليلي صفحة", call("list_add", list="shopping", text="حليب")),
    # The sentence would leave out what was set.
    ("ضيفي تلات حليبات", call("list_add", list="shopping", text="حليب", qty=3)),
    ("ذكّريني كل يوم بالدوا", call("schedule", kind="reminder", text="الدوا", in_minutes=60, recurrence="daily")),
    # Any other change keeps her words.
    ("صرفت خمسين", call("remember", kind="expense", text="غدا", data={"amount": 50})),
])
def test_anything_more_is_still_said_by_the_model(brain_db, message, made):  # noqa: F811
    reply, asked = _turn(message, made)
    assert asked >= 2 and "✅" not in reply  # (HERS is put in English for an English message)


def test_a_refused_add_is_never_answered_as_done(brain_db):  # noqa: F811
    reply, asked = _turn("ضيفي", call("list_add", list="shopping", text=""))
    assert asked == 2 and "ضفت" not in reply
    with active_user_profile_context(A):
        assert items.list_items("shopping") == []


def test_what_waits_to_be_told_is_told(brain_db, monkeypatch):  # noqa: F811
    row = {"id": "n1", "title": "سعر الذهب", "body": "نزل"}
    monkeypatch.setattr(context, "untold_results", lambda *a, **k: [row])
    seen = []
    monkeypatch.setattr(notify, "mark_seen", seen.extend)
    assert _turn("ضيفي حليب", call("list_add", list="shopping", text="حليب"))[1] == 2
    assert seen == ["n1"]
    # An answer tool ends the turn all the same, so what it did not say stays unseen.
    seen.clear()
    monkeypatch.setitem(loop.tools.HANDLERS, "scene_apply", lambda a, c: {"ok": True, "reply": "جهّزتها"})
    reply, asked = _turn("جهّزي الغرفة لفيلم", call("scene_apply", scene="movie"))
    assert "جهّزتها" in reply and asked == 1 and seen == []


def test_a_long_story_is_not_one_request():
    assert not quick_answer.one_request("كنت بالسوق امبارح شفت صاحبي القديم حكينا كتير الجو حلو ضيفي حليب للأغراض")

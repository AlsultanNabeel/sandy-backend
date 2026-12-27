"""«عدّلي كذا» during a fill (`tools_browser.fill_change`, `browser_ask.change`, `_changed`): the
field is changed on the fill's own page, under its gate, and the fill goes on. Waiting for his yes,
the change is made at once and the same question is asked with what the form now says, and his yes
still sends once; still filling, it is made before the question. Never a new fill, never the fill
dropped. A value he never said, or a field the form does not have, is not written and he is told
why. In a turn the held question stays. The agent itself a stand-in (no Steel here)."""
from __future__ import annotations

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401
from test_browser_fill import ARGS, URL, _fill, _job, _level, world  # noqa: F401

from app.brain import form_map, lang, loop, tools
from app.brain.ctx import TurnCtx
from app.features import browser_store
from app.utils.user_profiles import active_user_profile_context

FORM_HTML = ("<html><body><form action='/apply' method='post'>"
             "<label for='n'>Name</label><input id='n' name='name' type='text' required>"
             "<label for='e'>Email</label><input id='e' name='email' type='email' required>"
             "<select name='size'><option value=''>-</option><option value='s'>Small</option>"
             "<option value='l'>Large</option></select>"
             "<button type='submit'>Send</button></form></body></html>")


def _page(world):  # noqa: F811
    """The fill's page has its form, and the browser hands the form's object back."""
    world.result = FORM_HTML
    holder = world.clients[0]
    base = holder.answers["Runtime.evaluate"]

    def evaluate(params, session):
        if params["expression"].startswith("document.forms["):
            return {"result": {"objectId": "form0"}}
        return base(params, session)
    holder.answers["Runtime.evaluate"] = evaluate
    return holder


def _change(message, field, value, language="en"):
    with active_user_profile_context(A), lang.using(language):
        ctx = TurnCtx(user_id="userA", thread_id="t1", message=message)
        return tools.execute("fill_change", {"field": field, "value": value}, ctx)


def _set(holder):
    return [c["arguments"][0]["value"] for c in holder.of("Runtime.callFunctionOn")
            if c["functionDeclaration"] == form_map.SET_JS]


@pytest.mark.parametrize("language, message, words", [
    ("en", "change the email to x@example.com", "I changed «Email» to x@example.com"),
    ("ar", "عدّلي الإيميل خليه x@example.com", "غيّرت «Email» لـ x@example.com")])
def test_a_held_fill_changes_the_field_asks_the_same_question_and_his_yes_sends_once(world, language, message, words):  # noqa: F811
    _level("submit")
    [job] = _fill(language)["ids"]
    holder = _page(world)
    out = _change(message, "الإيميل" if language == "ar" else "Email", "x@example.com", language)
    assert out["ok"] and words in out["reply"] and "x@example.com" in out["reply"].split("\n")[-1]
    assert _set(holder) == [{"key": "email", "kind": "email", "text": "x@example.com"}]
    row = _job(job)
    assert row["status"] == browser_store.HELD and "Email: x@example.com" in row["summary"]
    assert "Name: Nabeel" in row["summary"]
    # The same fill: his yes sends it, once, from the one session opened.
    done = _fill(language, confirmed_job=job)
    assert done["ok"] and world.opened == [1]


def test_a_choice_is_changed_to_one_of_its_options(world):  # noqa: F811
    _level("submit")
    [job] = _fill("en")["ids"]
    holder = _page(world)
    out = _change("make the size large", "size", "Large")
    assert out["ok"] and _set(holder) == [{"key": "size", "kind": "select", "values": ["l"], "labels": ["Large"]}]
    assert "Large" in _job(job)["summary"]


@pytest.mark.parametrize("message, field, value, words", [
    ("change the email", "Email", "x@example.com", "I only write what you say"),
    ("change the city to Gaza", "City", "Gaza", "couldn't find a «City» field"),
    ("put my email in the name, x@example.com", "Name", "x@example.com", "doesn't fit")])
def test_what_is_not_his_or_not_on_the_form_is_never_written_and_he_is_told(world, message, field, value, words):  # noqa: F811
    _level("submit")
    [job] = _fill("en")["ids"]
    holder = _page(world)
    out = _change(message, field, value)
    assert out["ok"] is False and words in out["reply"] and _set(holder) == []
    # The fill still waits for his yes, as it was.
    row = _job(job)
    assert row["status"] == browser_store.HELD and "Email: n@example.com" in row["summary"]


def test_a_change_while_she_is_still_filling_is_made_before_the_question(world, monkeypatch):  # noqa: F811
    _level("submit")
    world.mode = "slow"
    monkeypatch.setattr(browser_store, "WAIT_S", 0.2)
    first = _fill("en")
    assert first["ok"] and _job(first["job"])["status"] == browser_store.RUNNING
    _page(world)
    out = _change("change the email to x@example.com", "Email", "x@example.com")
    assert out["ok"] and "carry on" in out["reply"]
    with active_user_profile_context(A):
        row = browser_store.wait(first["job"], 10)
    assert row["status"] == browser_store.HELD and "Email: x@example.com" in row["summary"]
    assert row["changed"][0]["ok"] and world.opened == [1]


def test_with_no_fill_open_she_says_so(world):  # noqa: F811
    out = _change("change the email to x@example.com", "Email", "x@example.com")
    assert out["ok"] is False and "no form being filled" in out["reply"]


def test_in_a_turn_the_question_stays_and_his_yes_after_the_change_sends(world):  # noqa: F811
    _level("submit")
    with active_user_profile_context(A):
        first = loop.run_turn("fill this form " + URL, user_id="userA", chat_id="userA",
                              complete=ScriptedModel(tools_reply(call("page_fill", **ARGS)), text_reply("...")))
        assert first["pending_state"]
        _page(world)
        model = ScriptedModel(tools_reply(call("fill_change", field="Email", value="x@example.com")),
                              text_reply("..."))
        second = loop.run_turn("change the email to x@example.com", user_id="userA", chat_id="userA", pending_state=first["pending_state"], complete=model)
        assert "I changed «Email» to x@example.com" in second["final_response"]
        assert second["pending_state"] == first["pending_state"]
        third = loop.run_turn("yes", user_id="userA", chat_id="userA",
                              pending_state=second["pending_state"], complete=ScriptedModel(text_reply("ok")))
    assert "accepted it" in third["final_response"] and world.opened == [1]


@pytest.mark.parametrize("said, value, made", [("خلي الأشخاص كتير", "كتير", None), ("خليهم لأربعة", "لأربعة", "4")])
def test_a_number_box_takes_a_number_and_nothing_else(world, said, value, made):  # noqa: F811
    _level("submit")
    [job] = _fill("ar")["ids"]
    holder = _page(world)
    world.result = FORM_HTML.replace("<select", "<label for='p'>People</label><input id='p' name='people' type='number'><select")
    out = _change(said, "People", value, "ar")
    assert out["ok"] is bool(made)
    assert _set(holder) == ([{"key": "people", "kind": "number", "text": made}] if made else [])
    assert ("ما بتنفع بخانة «People»" in out["reply"]) is not bool(made)
    assert ("People: 4" in _job(job)["summary"]) is bool(made)

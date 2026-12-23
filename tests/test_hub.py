"""The hub (phase nine, `features/hub`, `api/hub_api`): every section read from its own store with
its own switch, his own only; a held question answered from it runs as his answer in the chat,
once, and an old nonce is 409. In both languages."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, call, text_reply, tools_reply  # noqa: F401

from app import notify
from app.blocks import items
from app.brain import confirm, lang, pending
from app.brain.ctx import needs_confirmation
from app.features import hub, jobs
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"hub": ["userA", "userB"], "tasks": ["userA", "userB"], '
                                      '"jobs": ["userA", "userB"]}')
    monkeypatch.setattr("app.api.conversations_api.say_in", lambda *a, **k: True)
    return brain_db


def _held(db, thread="c1", profile=A):
    """A bulk delete waiting for his yes in conversation ``thread``."""
    with active_user_profile_context(profile):
        for t in ("حليب", "خبز"):
            items.add("shopping", t)
        ids = [r["id"] for r in items.list_items("shopping")]
        held = confirm.with_step(None, "list_delete", {"list": "shopping", "ids": ids}, "امسح التسوق", ids)
    pending.save(thread, profile["chat_id"], db, held, None)
    return held


def _fill(db):
    with active_user_profile_context(A):
        notify.deliver("t1", "مراقبة الأسعار", "نزل السعر", "ar", {}, [], [], "")
        jobs._coll().insert_one({"_id": "j1", "title": "المقارنة", "status": jobs.DONE, "result": None,
                                 "seen": False, "told_at": datetime.now(timezone.utc),
                                 "created_at": datetime.now(timezone.utc), "thread_id": "c1"})
    _held(db)


@pytest.mark.parametrize("language", ["ar", "en"])
def test_every_section_and_the_count(on, language):
    _fill(on)
    with active_user_profile_context(A), lang.using(language):
        got = hub.read("userA")
        assert [i["kind"] for i in got["results"]] and {i["kind"] for i in got["results"]} == {"result", "job"}
        question = got["waiting"][0]
        assert question["kind"] == "question" and question["actions"] == ["yes", "no"]
        assert question["nonce"] and question["destructive"] and question["thread"] == "c1"
        assert got["count"] == 3
        assert got["results"][0]["title"] in (lang.say("hub_result", title="مراقبة الأسعار"),
                                              lang.say("hub_job_done", title="المقارنة"))


def test_another_account_sees_nothing(on):
    _fill(on)
    with active_user_profile_context(B):
        assert hub.read("userB")["count"] == 0


def test_a_section_off_is_not_there(on, monkeypatch):
    _fill(on)
    monkeypatch.setenv("SANDY_FLAGS", '{"hub": ["userA"]}')
    with active_user_profile_context(A):
        got = hub.read("userA")
    assert got["results"] == [] and got["waiting"]


def test_yes_runs_once_and_a_second_tap_is_gone(on):
    held = _held(on)
    with active_user_profile_context(A):
        out = hub.answer("userA", "c1", held["nonce"], "yes")
        assert items.list_items("shopping") == [] and not out["pending"]
        with pytest.raises(hub.Gone):
            hub.answer("userA", "c1", held["nonce"], "yes")


def test_an_old_nonce_is_gone(on):
    _held(on)
    with active_user_profile_context(A), pytest.raises(hub.Gone):
        hub.answer("userA", "c1", "old", "yes")


def test_no_keeps_everything(on):
    held = _held(on)
    with active_user_profile_context(A):
        hub.answer("userA", "c1", held["nonce"], "no")
        assert len(items.list_items("shopping")) == 2


def test_another_accounts_question_is_gone(on):
    held = _held(on)
    with active_user_profile_context(B), pytest.raises(hub.Gone):
        hub.answer("userB", "c1", held["nonce"], "yes")


def test_no_to_a_suggestion_counts_as_refused(on, monkeypatch):
    from test_suggestions import _make  # noqa: F401 — the suggestion fixture's own maker
    from app.features import suggestions_store as S
    monkeypatch.setenv("SANDY_FLAGS", '{"hub": ["userA"], "routines": ["userA"], "tasks": ["userA"]}')
    S.init_suggestions_store(on)
    on.sandy_users.insert_one({"_id": "userA"})
    row = _make()
    with active_user_profile_context(A):
        offered = S.offer(S.get(row["id"]), "summary")
    pending.save("c2", "userA", on, offered, None)
    with active_user_profile_context(A):
        hub.answer("userA", "c2", offered["nonce"], "no")
        assert S.get(row["id"])["status"] == S.REFUSED


def test_the_api_says_question_gone_in_his_language(on, monkeypatch):
    from flask import Flask

    from app.api import hub_api
    app = Flask(__name__)
    monkeypatch.setattr("app.api.hub_api.require_tenant", lambda f: f)
    hub_api.register_hub_api(app)
    with app.test_request_context(json={"thread": "c1", "nonce": "x", "said": "yes"}), \
            active_user_profile_context(A), lang.using("en"):
        body, status = app.view_functions["api_hub_answer"](claims={"user_id": "userA"})
    assert status == 409 and body.get_json() == {"error": "question_gone",
                                                 "message": lang.PHRASES["hub_question_gone"]["en"]}


def test_off_without_the_switch(on, monkeypatch):
    from flask import Flask

    from app.api import hub_api
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    app = Flask(__name__)
    monkeypatch.setattr("app.api.hub_api.require_tenant", lambda f: f)
    hub_api.register_hub_api(app)
    with app.test_request_context():
        assert app.view_functions["api_hub"](claims={"user_id": "userA"})[1] == 404


@pytest.mark.parametrize("result, destructive", [
    (needs_confirmation("أحذف الجهاز"), True), (needs_confirmation("أشيل جدول"), True),
    (needs_confirmation("أضيف ٣ مهام", ["s:1"], destructive=False), False)])
def test_the_tool_says_whether_its_yes_takes_something_away(on, result, destructive):
    """A dropped table (`table_change`) and a removed device were not marked: guessed by the tool's name."""
    pending.save("c1", "userA", on, confirm.add(None, "table_change", {}, result), None)
    with active_user_profile_context(A):
        assert hub.read("userA")["waiting"][0].get("destructive", False) is destructive

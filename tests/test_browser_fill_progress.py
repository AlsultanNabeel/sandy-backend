"""A fill in the background keeps one progress line in his chat, rewritten in place, and takes
it out once what came of it is told. On 12 Dec 2026 every look was a new «⏳ لسا بعبّي على …»
bubble, and a long fill filled his chat with them. In both languages, and only in his own
conversation."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import mongomock
import pytest
from brain_fakes import brain_db  # noqa: F401

from app.api import conversations_api
from app.api.conversations_api import drop_progress, say_in
from app.brain import lang
from app.features import browser_job, browser_store
from app.features import browser_told
from app.utils.user_profiles import active_user_profile_context

C7 = "c7" * 16
JOB = "1446ccfffcfd43188e17eb208cc0a7d2"


def _said(db, cid=C7):
    return [m["text"] for m in (db["conversations"].find_one({"_id": cid}) or {}).get("messages") or []]


def test_a_fills_progress_line_is_rewritten_in_place_and_others_stay():
    db = mongomock.MongoClient().db
    assert say_in(db, "userA", C7, "his line", role="user")
    assert say_in(db, "userA", C7, "at «Name»", live={"job": JOB}, progress=JOB)
    assert say_in(db, "userA", C7, "at «Telephone»", live={"job": JOB}, progress=JOB)
    assert say_in(db, "userA", C7, "another fill", progress="other-job")
    messages = db["conversations"].find_one({"_id": C7})["messages"]
    assert [m["text"] for m in messages] == ["his line", "at «Telephone»", "another fill"]
    assert messages[1]["progress"] == JOB and messages[1]["live"] == {"job": JOB}


def test_its_line_is_taken_out_of_his_conversation_only():
    db = mongomock.MongoClient().db
    say_in(db, "userA", C7, "his line", role="user")
    say_in(db, "userA", C7, "at «Name»", progress=JOB)
    # Someone else's account, with the same conversation id and job, takes nothing out of his.
    assert not say_in(db, "userB", C7, "theirs", progress=JOB)
    drop_progress(db, "userB", C7, JOB)
    assert _said(db) == ["his line", "at «Name»"]
    drop_progress(db, "userA", C7, JOB)
    assert _said(db) == ["his line"]


def _running(db, language):
    now = datetime.now(timezone.utc)
    db[browser_store.COLLECTION].insert_one({
        "_id": JOB, "user_id": "userA", "site": "httpbin.org", "status": browser_store.RUNNING,
        "thread_id": C7, "lang": language, "detached": True, "closed_at": None,
        "created_at": now, "updated_at": now, "progress": {"field": "Name"}})


@pytest.mark.parametrize("language, words", [("ar", "لسا بعبّي"), ("en", "Still filling")])
def test_a_long_fill_writes_one_line_and_only_when_it_changed(brain_db, monkeypatch, language, words):  # noqa: F811
    _running(brain_db, language)
    monkeypatch.setattr(browser_store, "WAIT_S", 0)
    monkeypatch.setattr(browser_job, "WAIT_S", 0)
    monkeypatch.setattr(browser_job, "PROGRESS_S", 0.01)
    writes = []
    real = conversations_api.say_in
    monkeypatch.setattr(conversations_api, "say_in", lambda *a, **k: writes.append(a[3]) or real(*a, **k))

    async def run():
        task = asyncio.ensure_future(browser_job._progressing(JOB))
        await asyncio.sleep(0.15)
        brain_db[browser_store.COLLECTION].update_one({"_id": JOB}, {"$set": {"progress": {"field": "Telephone"}}})
        await asyncio.sleep(0.15)
        task.cancel()

    with active_user_profile_context({"chat_id": "userA", "permissions": "all", "relation": "user"}):
        asyncio.run(run())
    said = _said(brain_db)
    assert len(writes) == 2 and len(said) == 1
    assert words in said[0] and "Telephone" in said[0]


@pytest.mark.parametrize("language, status, words", [
    ("ar", browser_store.DONE, "httpbin.org"), ("en", browser_store.DONE, "httpbin.org"),
    ("ar", browser_store.HELD, "(اه/لأ)"), ("en", browser_store.HELD, "(yes/no)")])
def test_its_end_told_takes_the_progress_line_out(brain_db, monkeypatch, language, status, words):  # noqa: F811
    monkeypatch.setattr(browser_told, "_push", lambda uid, body: None)
    _running(brain_db, language)
    with lang.using(language):
        say_in(brain_db, "userA", C7, lang.say("fill_progress", site="httpbin.org", where=""), progress=JOB)
    brain_db[browser_store.COLLECTION].update_one({"_id": JOB}, {"$set": {"status": status, "summary": "Name: x"}})
    browser_told._tell_as("userA", JOB)
    said = _said(brain_db)
    assert len(said) == 1 and words in said[0]
    assert "progress" not in brain_db["conversations"].find_one({"_id": C7})["messages"][0]


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_line_written_as_the_fill_ends_is_taken_out_again(brain_db, monkeypatch, language):  # noqa: F811
    """The look read it running, the end was told and its line taken out, then the look wrote:
    the line it wrote after the end goes, so no «still filling» stays under the result."""
    _running(brain_db, language)
    monkeypatch.setattr(browser_store, "WAIT_S", 0)
    monkeypatch.setattr(browser_job, "WAIT_S", 0)
    monkeypatch.setattr(browser_job, "PROGRESS_S", 0.01)
    real = conversations_api.say_in

    def ends_first(*a, **k):
        # The fill ends (and its end is told) between the look's read and its write.
        brain_db[browser_store.COLLECTION].update_one({"_id": JOB}, {"$set": {"status": browser_store.DONE}})
        real(brain_db, "userA", C7, "the result")
        drop_progress(brain_db, "userA", C7, JOB)
        return real(*a, **k)

    monkeypatch.setattr(conversations_api, "say_in", ends_first)

    async def run():
        await asyncio.wait_for(browser_job._progressing(JOB), 2)

    with active_user_profile_context({"chat_id": "userA", "permissions": "all", "relation": "user"}):
        asyncio.run(run())
    assert _said(brain_db) == ["the result"]

"""Every way a fill ends is told in the chat he asked from, in his language, with why: a fill
cut by a restart (`close_held`) or whose holder died (`sweep`, «lost») writes its own message
there too, once, not only the ones that ended in their own thread. On 12 Nov he heard nothing
of a fill and asked «شو صار بالتعبئة؟»."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import brain_db, chat_lines  # noqa: F401

from app.features import browser_sessions, browser_store
from app.integrations import steel_client

C7 = "c7" * 16


@pytest.fixture
def db(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setattr(steel_client, "release", lambda sid, seconds=0, timeout=None: True)
    monkeypatch.setattr(steel_client, "closed", lambda sid, **kw: True, raising=False)
    return brain_db


def _row(db, language, **more):
    old = datetime.now(timezone.utc) - timedelta(minutes=10)
    row = {"_id": "job-1", "user_id": "userA", "site": "httpbin.org", "status": browser_store.RUNNING,
           "steel_id": "st1", "thread_id": C7, "lang": language, "detached": True, "beat_at": old,
           "closed_at": None, "created_at": old, "updated_at": old, **more}
    db[browser_store.COLLECTION].insert_one(row)
    return row


def _said(db):
    return [m["text"] for m in chat_lines(db, C7)]


@pytest.mark.parametrize("language, words", [("ar", "السيرفر عم يعيد تشغيله"), ("en", "server is restarting")])
def test_a_fill_cut_by_a_restart_is_told_in_his_chat(db, monkeypatch, language, words):
    row = _row(db, language)
    monkeypatch.setattr(browser_sessions, "_HELD", {"job-1": {"row": row, "user_id": "userA"}})
    browser_sessions.close_held()
    said = _said(db)
    assert len(said) == 1 and words in said[0] and "httpbin.org" in said[0]


@pytest.mark.parametrize("language, words", [("ar", "الشغل اللي كان ماسكها وقف"), ("en", "work holding it stopped")])
def test_a_fill_whose_holder_died_is_told_in_his_chat_once(db, language, words):
    _row(db, language)
    browser_sessions.sweep()
    browser_sessions.sweep()
    said = _said(db)
    assert len(said) == 1 and words in said[0]
    assert db[browser_store.COLLECTION].find_one({"_id": "job-1"})["reason"] == "lost"


@pytest.mark.parametrize("ago, told", [(timedelta(minutes=5), 1), (timedelta(hours=3), 0)])
def test_a_fill_closed_without_its_end_written_is_told_soon_or_not_at_all(db, ago, told):
    _row(db, "en")
    then = datetime.now(timezone.utc) - ago
    db[browser_store.COLLECTION].update_one({"_id": "job-1"}, {"$set": {"closed_at": then, "beat_at": then}})
    browser_sessions.sweep()
    browser_sessions.sweep()
    assert len(_said(db)) == told


def test_a_fill_that_ended_already_is_not_told_again_by_the_sweep(db):
    _row(db, "en", status=browser_store.DONE)
    browser_sessions.sweep()
    assert _said(db) == []


@pytest.mark.parametrize("language, words, never", [
    ("ar", "ممكن يكون النموذج انبعت", "ما انبعت شي"), ("en", "may or may not have been sent", "Nothing was sent")])
@pytest.mark.parametrize("how", ["exit", "sweep", "boot"])
def test_a_fill_cut_after_his_yes_is_never_told_as_not_sent(db, monkeypatch, language, words, never, how):
    row = _row(db, language, status=browser_store.APPROVED)
    _cut_by(how, monkeypatch, row)
    said = _said(db)
    assert len(said) == 1 and words in said[0] and never not in said[0]


@pytest.mark.parametrize("language, words", [("ar", "غير اللي بعته إنت"), ("en", "what you sent yourself")])
def test_a_page_in_his_hands_cut_by_a_restart_says_only_he_could_have_sent_it(db, monkeypatch, language, words):
    row = _row(db, language, status=browser_store.HANDED, his=True)
    _cut_by("exit", monkeypatch, row)
    said = _said(db)
    assert len(said) == 1 and words in said[0]


@pytest.mark.parametrize("language, words", [("ar", "السيرفر عم يعيد تشغيله"), ("en", "server is restarting")])
def test_a_fill_of_a_process_killed_outright_is_told_at_the_next_boot_once(db, monkeypatch, language, words):
    row = _row(db, language)
    _cut_by("boot", monkeypatch, row)
    _cut_by("boot", monkeypatch, row)
    said = _said(db)
    assert len(said) == 1 and words in said[0]


def _cut_by(how, monkeypatch, row):
    if how == "exit":
        monkeypatch.setattr(browser_sessions, "_HELD", {row["_id"]: {"row": row, "user_id": "userA"}})
        browser_sessions.close_held()
    elif how == "sweep":
        browser_sessions.sweep()
    else:
        monkeypatch.setattr(steel_client, "configured", lambda: True)
        monkeypatch.setattr(steel_client, "live_sessions", lambda: [
            {"id": "st1", "created_at": row["created_at"], "mark": steel_client.config.ENV_MARK}])
        browser_sessions.close_orphans()

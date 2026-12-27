"""A conversation's lines are documents of their own, and the app reads them a page at a time.

Before, every line was pushed onto the conversation's one document. A long thread
would reach Mongo's 16 MB cap, and from then on every new line failed to save with only a log
warning; opening it also sent the whole thread to the phone.
"""
from __future__ import annotations

import uuid

import mongomock
import pytest


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    from app.features import chat_lines

    # Making an index again over rows it holds is nothing in Mongo; mongomock then forgets that
    # the index is partial and refuses every line with no id. Made once here, while it is empty.
    real = chat_lines.make_indexes
    monkeypatch.setattr(chat_lines, "make_indexes", lambda raw: raw.index_information() or real(raw))
    db = mongomock.MongoClient().db
    return create_app(mongo_db=db).test_client(), db


def _h(uid):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def _say(c, cid, text, role="user", uid="u1", **extra):
    r = c.post(f"/api/conversations/{cid}/messages",
               json={"role": role, "text": text, **extra}, headers=_h(uid))
    assert r.status_code == 200
    return r


def _texts(c, cid, uid="u1", **args):
    r = c.get(f"/api/conversations/{cid}", query_string=args, headers=_h(uid))
    assert r.status_code == 200
    body = r.get_json()
    return [m["text"] for m in body["messages"]], body.get("next")


def test_lines_are_kept_apart_from_the_conversation(env):
    c, db = env
    cid = uuid.uuid4().hex
    for i in range(5):
        _say(c, cid, f"line {i}")
    assert "messages" not in db.conversations.find_one({"_id": cid})
    assert db.conversation_messages.count_documents({"conversation_id": cid, "user_id": "u1"}) == 5


def test_the_newest_page_comes_first_and_older_ones_on_request(env):
    c, _ = env
    cid = uuid.uuid4().hex
    for i in range(13):
        _say(c, cid, f"line {i}")

    newest, before = _texts(c, cid, limit=10)
    assert newest == [f"line {i}" for i in range(3, 13)]
    assert _texts(c, cid, limit=10, before=before) == ([f"line {i}" for i in range(3)], None)


def test_an_app_that_asks_for_no_page_gets_the_whole_thread(env):
    """The app from before pages cannot ask for the rest: a page alone would hide his old lines,
    and it would take a shorter thread for one with nothing new."""
    from app.api import conversations_api

    c, _ = env
    cid = uuid.uuid4().hex
    for i in range(conversations_api.MAX_PAGE + 5):
        _say(c, cid, f"line {i}")
    texts, before = _texts(c, cid)
    assert len(texts) == conversations_api.MAX_PAGE + 5 and before is None
    assert len(_texts(c, cid, limit=10_000)[0]) == conversations_api.MAX_PAGE


def test_a_line_sent_again_under_its_id_is_kept_once(env):
    c, _ = env
    cid = uuid.uuid4().hex
    cmid = uuid.uuid4().hex
    _say(c, cid, "مرحبا", client_msg_id=cmid)
    _say(c, cid, "مرحبا", client_msg_id=cmid)
    assert _texts(c, cid)[0] == ["مرحبا"]


def test_another_users_lines_are_never_read_or_removed(env):
    c, db = env
    cid = uuid.uuid4().hex
    _say(c, cid, "سر")
    assert c.get(f"/api/conversations/{cid}", headers=_h("u2")).status_code == 404
    c.delete(f"/api/conversations/{cid}", headers=_h("u2"))
    assert db.conversation_messages.count_documents({"conversation_id": cid}) == 1
    assert c.get("/api/conversations/search", query_string={"q": "سر"},
                 headers=_h("u2")).get_json()["items"] == []


def test_deleting_a_conversation_takes_its_lines(env):
    c, db = env
    cid = uuid.uuid4().hex
    _say(c, cid, "one")
    _say(c, cid, "two", role="sandy")
    c.delete(f"/api/conversations/{cid}", headers=_h("u1"))
    assert db.conversation_messages.count_documents({"conversation_id": cid}) == 0


def test_rewind_takes_the_last_reply_and_the_line_it_answered(env):
    c, _ = env
    cid = uuid.uuid4().hex
    _say(c, cid, "first")
    _say(c, cid, "reply one", role="sandy")
    _say(c, cid, "second")
    _say(c, cid, "reply two", role="sandy")
    r = c.post(f"/api/conversations/{cid}/rewind", json={}, headers=_h("u1"))
    assert r.get_json()["dropped"] == 2
    assert _texts(c, cid)[0] == ["first", "reply one"]


def test_search_finds_a_line_and_a_title(env):
    c, _ = env
    by_line, by_title = uuid.uuid4().hex, uuid.uuid4().hex
    _say(c, by_line, "hello there")
    _say(c, by_line, "the hotel in Cairo", role="sandy")
    _say(c, by_title, "Cairo trip")
    items = c.get("/api/conversations/search", query_string={"q": "cairo"},
                  headers=_h("u1")).get_json()["items"]
    found = {i["id"]: i["snippet"] for i in items}
    assert found == {by_line: "the hotel in Cairo", by_title: "Cairo trip"}


@pytest.mark.parametrize("line, q, shown", [
    ("كلام كتير قبل الموضوع " * 12 + "حجزت أوتيل البتراء بعمّان", "اوتيل البترا", "أوتيل البتراء بعمّان"),
    ("a long talk about other things " * 9 + "and the hotel in Cairo", "cairo", "hotel in Cairo"),
])
def test_a_found_line_is_shown_from_the_words_searched_for(env, line, q, shown):
    c, _ = env
    _say(c, uuid.uuid4().hex, line)
    [item] = c.get("/api/conversations/search", query_string={"q": q}, headers=_h("u1")).get_json()["items"]
    assert item["snippet"].startswith("…") and shown in item["snippet"]
    assert len(item["snippet"]) <= 60, "the words are near its start: the app shows one line"


def test_a_fills_progress_line_is_rewritten_then_taken_out(env):
    from app.api.conversations_api import drop_progress, say_in

    c, db = env
    cid = uuid.uuid4().hex
    _say(c, cid, "عبّيلي الفورم")
    assert say_in(db, "u1", cid, "لسا بعبّي 1", progress="job-12345678")
    assert say_in(db, "u1", cid, "لسا بعبّي 2", progress="job-12345678")
    assert _texts(c, cid)[0] == ["عبّيلي الفورم", "لسا بعبّي 2"]
    drop_progress(db, "u1", cid, "job-12345678")
    assert _texts(c, cid)[0] == ["عبّيلي الفورم"]

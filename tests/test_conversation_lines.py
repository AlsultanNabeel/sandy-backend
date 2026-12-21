"""A conversation's lines are documents of their own, and the app reads them a page at a time.

Until 21 Dec 2026 every line was pushed onto the conversation's one document. A long thread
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
    from app.api import conversations_api

    c, _ = env
    cid = uuid.uuid4().hex
    total = conversations_api.PAGE + 30
    for i in range(total):
        _say(c, cid, f"line {i}")

    newest, before = _texts(c, cid)
    assert newest == [f"line {i}" for i in range(30, total)]
    older, after_that = _texts(c, cid, before=before)
    assert older == [f"line {i}" for i in range(30)]
    assert after_that is None

    small, _ = _texts(c, cid, limit=3)
    assert small == [f"line {i}" for i in range(total - 3, total)]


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


def _migrate():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parent.parent / "scripts" / "migrate_conversation_lines.py"
    spec = importlib.util.spec_from_file_location("migrate_conversation_lines", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.migrate


def test_a_thread_kept_the_old_way_is_moved_once_and_keeps_its_order(env):
    migrate = _migrate()
    c, db = env
    cid = uuid.uuid4().hex
    db.conversations.insert_one({"_id": cid, "user_id": "u1", "title": "t", "updated_at": "x",
                                 "messages": [{"role": "user", "text": "old 1", "client_msg_id": "m" * 10},
                                              {"role": "sandy", "text": "old 2"}]})
    _say(c, cid, "new after the deploy")

    assert migrate(db, apply=False) == {"threads": 1, "lines": 2, "largest": 2, "duplicates": 0}
    assert _texts(c, cid)[0] == ["new after the deploy"]

    # A run that stopped after one line, before the array was taken off.
    db.conversation_messages.insert_one({"user_id": "u1", "conversation_id": cid, "seq": -2,
                                         "role": "user", "text": "old 1", "client_msg_id": "m" * 10})
    assert migrate(db, apply=True)["threads"] == 1
    assert migrate(db, apply=True)["threads"] == 0
    assert _texts(c, cid)[0] == ["old 1", "old 2", "new after the deploy"]
    assert "messages" not in db.conversations.find_one({"_id": cid})
    assert db.conversation_messages.count_documents({"conversation_id": cid}) == 3

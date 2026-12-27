"""A conversation's lines are documents of their own, and the app reads them a page at a time.

Before, every line was pushed onto the conversation's one document. A long thread
would reach Mongo's 16 MB cap, and from then on every new line failed to save with only a log
warning; opening it also sent the whole thread to the phone.
"""
from __future__ import annotations

import importlib.util
import uuid
from pathlib import Path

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


# ── a thread kept the old way, before and after it is moved ──

@pytest.fixture()
def script():
    path = Path(__file__).resolve().parent.parent / "scripts" / "migrate_conversation_lines.py"
    spec = importlib.util.spec_from_file_location("migrate_conversation_lines", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ASKED = "m" * 10


def _old_thread(db, n=2, uid="u1", **more):
    """A conversation as the server before this one kept it: `n` exchanges in its document."""
    cid = uuid.uuid4().hex
    lines = []
    for i in range(n):
        lines += [{"role": "user", "text": f"old q{i}", "ts": "x", "client_msg_id": f"{ASKED}{i}"},
                  {"role": "sandy", "text": f"old a{i}", "ts": "x", "reply_to": f"{ASKED}{i}"}]
    db.conversations.insert_one({"_id": cid, "user_id": uid, "title": "t", "created_at": "x",
                                 "updated_at": "x", "messages": lines, **more})
    return cid


def _dump(db):
    return [sorted(db[n].find(), key=lambda d: str(d["_id"])) for n in ("conversations", "conversation_messages")]


@pytest.fixture(params=["not moved", "moved half way", "moved"])
def state(request, env, script):
    """The same thread must look and act the same in each."""
    def put(db, cid):
        if request.param == "moved":
            script.migrate(db, apply=True)
        if request.param == "moved half way":
            old = db.conversations.find_one({"_id": cid})["messages"]
            db.conversation_messages.insert_many(
                [{**m, "user_id": "u1", "conversation_id": cid, "seq": i - len(old)}
                 for i, m in enumerate(old[:-1])])
    return put


def test_an_old_thread_is_read_whole_and_by_page(env, state):
    c, db = env
    cid = _old_thread(db)
    state(db, cid)
    _say(c, cid, "new")
    everything = ["old q0", "old a0", "old q1", "old a1", "new"]
    assert _texts(c, cid) == (everything, None)
    assert _texts(c, cid, limit=5) == (everything, None)
    got, before, pages = [], None, 0
    while pages == 0 or before is not None:
        page, before = _texts(c, cid, limit=2, **({"before": before} if before is not None else {}))
        got, pages = page + got, pages + 1
    assert got == everything and pages == 3
    assert c.get(f"/api/conversations/{cid}", headers=_h("u2")).status_code == 404


def test_a_line_of_an_old_thread_sent_again_is_kept_once(env, state):
    c, db = env
    cid = _old_thread(db)
    state(db, cid)
    _say(c, cid, "old q1", client_msg_id=f"{ASKED}1")
    _say(c, cid, "old a1", role="sandy", client_msg_id=f"{ASKED}1")
    assert len(_texts(c, cid)[0]) == 4


def test_a_rewind_in_an_old_thread(env, state):
    c, db = env
    cid = _old_thread(db)
    state(db, cid)
    r = c.post(f"/api/conversations/{cid}/rewind", json={"client_msg_id": f"{ASKED}1"}, headers=_h("u1"))
    assert r.get_json()["dropped"] == 2
    assert _texts(c, cid)[0] == ["old q0", "old a0"]
    _say(c, cid, "instead")
    assert _texts(c, cid)[0] == ["old q0", "old a0", "instead"]


def test_a_reply_of_an_old_thread_cut_short_and_a_question_answered_again(env, state):
    from app.api import conversations_api as C

    c, db = env
    cid = _old_thread(db)
    state(db, cid)
    c.post(f"/api/conversations/{cid}/stop", headers=_h("u1"), json={"partial": "old", "client_msg_id": f"{ASKED}1"})
    assert _texts(c, cid)[0][-1] == "old"
    c.post(f"/api/conversations/{cid}/stop", headers=_h("u1"), json={"partial": "", "client_msg_id": f"{ASKED}1"})
    assert _texts(c, cid)[0][-1] == "old q1"
    C.keep_turn(db, "u1", cid, "again-12345", "old q1", [], {"reply": "better"}, None)
    lines = c.get(f"/api/conversations/{cid}", headers=_h("u1")).get_json()["messages"]
    assert [m["text"] for m in lines] == ["old q0", "old a0", "old q1", "better"]
    assert lines[2]["answered_as"] == "again-12345"


def test_an_old_thread_is_found_by_its_words(env, state):
    c, db = env
    cid = _old_thread(db)
    state(db, cid)
    items = c.get("/api/conversations/search", query_string={"q": "a1"}, headers=_h("u1")).get_json()["items"]
    assert [(i["id"], i["snippet"]) for i in items] == [(cid, "old a1")]


def test_the_progress_line_of_an_old_thread(env, state):
    from app.api.conversations_api import drop_progress, say_in

    c, db = env
    cid = _old_thread(db, 1)
    db.conversations.update_one({"_id": cid}, {"$push": {"messages": {"role": "sandy", "text": "1", "progress": "job-12345678"}}})
    state(db, cid)
    assert say_in(db, "u1", cid, "2", progress="job-12345678")
    assert _texts(c, cid)[0] == ["old q0", "old a0", "2"]
    drop_progress(db, "u1", cid, "job-12345678")
    assert _texts(c, cid)[0] == ["old q0", "old a0"]


def test_reading_an_old_thread_moves_nothing(env):
    c, db = env
    cid = _old_thread(db)
    before = _dump(db)
    _texts(c, cid)
    _texts(c, cid, limit=2)
    assert _dump(db) == before


def test_a_chat_the_old_way_marked_full_goes_on(env, script):
    c, db = env
    cid = _old_thread(db, full=True)
    _say(c, cid, "there is room again")
    assert _texts(c, cid)[0][-1] == "there is room again"
    script.migrate(db, apply=True)
    assert "full" not in db.conversations.find_one({"_id": cid})


# ── the move itself ──

def test_without_apply_nothing_is_written_and_the_count_says_where_he_stands(env, script):
    c, db = env
    _old_thread(db, 3)
    _old_thread(db, 1, uid="u2")
    _say(c, uuid.uuid4().hex, "born in the new form")
    db.conversations.insert_one({"_id": "empty-one", "user_id": "u1", "messages": []})
    before = _dump(db)
    counts = script.migrate(db, apply=False)
    assert _dump(db) == before
    assert {k: counts[k] for k in ("total", "new_form", "old_form", "old_empty", "old_lines", "largest", "moved")} == {
        "total": 4, "new_form": 1, "old_form": 3, "old_empty": 1, "old_lines": 8, "largest": 6, "moved": 0}
    said = script.report(counts, False)
    assert "already in the new form: 1" in said and "in the old form: 3" in said and "NOTHING WAS WRITTEN" in said
    assert "old q0" not in said


def test_a_second_run_changes_nothing(env, script):
    c, db = env
    cid, theirs = _old_thread(db, 3), _old_thread(db, 1, uid="u2")
    _say(c, cid, "new")
    shown = _texts(c, cid), _texts(c, theirs, uid="u2")
    first = script.migrate(db, apply=True)
    assert (first["moved"], first["old_lines"]) == (2, 8) and "Nothing is left" in script.report(first, True)
    after = _dump(db)
    second = script.migrate(db, apply=True)
    assert second["moved"] == second["old_form"] == 0 and _dump(db) == after
    assert (_texts(c, cid), _texts(c, theirs, uid="u2")) == shown
    assert db.conversations.count_documents({"messages": {"$exists": True}}) == 0
    assert "Everything is moved already" in script.report(script.migrate(db, apply=False), False)


def test_a_move_that_stopped_and_a_rewind_after_it_leave_nothing_twice(env, script):
    c, db = env
    cid = _old_thread(db)
    old = db.conversations.find_one({"_id": cid})["messages"]
    db.conversation_messages.insert_many([{**m, "user_id": "u1", "conversation_id": cid, "seq": i - 4}
                                          for i, m in enumerate(old)])
    c.post(f"/api/conversations/{cid}/rewind", json={}, headers=_h("u1"))   # two lines go: the rest is -2, -1
    script.migrate(db, apply=True)
    assert _texts(c, cid)[0] == ["old q0", "old a0"]
    assert db.conversation_messages.count_documents({"conversation_id": cid}) == 2


def test_a_thread_changed_while_it_is_moved_is_read_again(env, script, monkeypatch):
    c, db = env
    cid = _old_thread(db)
    real, hit = script._insert, []

    def insert(lines, row):
        if not hit:
            hit.append(1)
            c.post(f"/api/conversations/{cid}/stop", headers=_h("u1"),
                   json={"partial": "cut", "client_msg_id": f"{ASKED}1"})
        return real(lines, row)
    monkeypatch.setattr(script, "_insert", insert)
    counts = script.migrate(db, apply=True)
    assert counts["moved"] == 1 and counts["busy"] == 0
    assert _texts(c, cid)[0] == ["old q0", "old a0", "old q1", "cut"]


def test_repeated_ids_lose_no_words(env, script):
    c, db = env
    cid = _old_thread(db, 1)
    db.conversations.update_one({"_id": cid}, {"$push": {"messages": {"$each": [
        {"role": "user", "text": "old q0", "client_msg_id": f"{ASKED}0"},
        {"role": "sandy", "text": "another answer", "reply_to": f"{ASKED}0"}]}}})
    assert script.migrate(db, apply=True)["repeated"] == 1
    assert _texts(c, cid)[0] == ["old q0", "old a0", "another answer"]


def test_a_thread_it_does_not_understand_is_left_as_it_is(env, script):
    _c, db = env
    db.conversations.insert_one({"_id": "odd-thread", "user_id": "u1", "messages": ["words"]})
    counts = script.migrate(db, apply=True)
    assert counts["unreadable"] == 1 and counts["moved"] == 0
    assert db.conversations.find_one({"_id": "odd-thread"})["messages"] == ["words"]
    assert "LEFT in the old form: 1" in script.report(counts, True)

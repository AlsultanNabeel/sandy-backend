"""What is deleted stays deleted: a conversation takes her memory of it with it, and a reply being
written as the conversation or the whole account is erased writes nothing back. A stop belongs to
the reply it was pressed on, not to the quick new message after it."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import mongomock
import pytest

from app import db as appdb
from app.blocks import events
from app.brain import stm, stops
from app.features import account_delete, threads


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    from app.api.server import create_app
    db = mongomock.MongoClient().db
    app = create_app(mongo_db=db)
    appdb.configure(db)
    monkeypatch.setattr(threads, "END_WAIT_S", 0.0)
    yield app.test_client(), db, monkeypatch
    appdb.reset()


def _h(uid="u1"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def _ask(env, cid, during=lambda: None):
    """One turn through the route; ``during`` happens while she answers."""
    c, _, monkeypatch = env
    from app.brain import loop

    def turn(message, user_id, chat_id, *, conversation_id=None, **_kw):
        during()
        return {"final_response": "تمام", "pending_state": None, "execution_result": {},
                "writes": loop.Writes(lambda: stm.save(conversation_id, user_id, message, "تمام"))}
    monkeypatch.setattr(loop, "run_turn", turn)
    return c.post("/api/agent", headers=_h(), json={"message": "رقمي 5566", "conversation_id": cid,
                                                     "client_msg_id": uuid.uuid4().hex})


def test_a_deleted_conversation_takes_her_memory_of_it(env):
    c, db, _ = env
    cid, other = uuid.uuid4().hex, uuid.uuid4().hex
    assert _ask(env, cid).status_code == 200 and _ask(env, other).status_code == 200
    db.sandy_entries.insert_many([{"_id": n, "user_id": "u1", "chat_id": "u1", "kind": "summary", "text": "حكى رقمه",
                                   "data": {"thread_id": t}} for n, t in (("a", cid), ("b", other))])
    db.sandy_pending_state.insert_one({"_id": f"u1:{cid}", "chat_id": "u1", "pending": {}})
    assert c.delete(f"/api/conversations/{cid}", headers=_h()).status_code == 200
    assert [d["key"] for d in db.sandy_stm.find()] == [f"{other}:u1"]
    assert [d["_id"] for d in db.sandy_entries.find({"kind": "summary"})] == ["b"]
    assert not db.sandy_pending_state.count_documents({"_id": f"u1:{cid}"})


def test_another_accounts_conversation_keeps_its_memory(env):
    c, db, _ = env
    cid = uuid.uuid4().hex
    _ask(env, cid)
    c.delete(f"/api/conversations/{cid}", headers=_h("u2"))
    assert db.sandy_stm.count_documents({}) == 1 and db.conversations.count_documents({}) == 1


def test_a_reply_that_ends_after_its_conversation_was_deleted_writes_nothing(env):
    c, db, _ = env
    cid = uuid.uuid4().hex
    _ask(env, cid, during=lambda: c.delete(f"/api/conversations/{cid}", headers=_h()))
    assert events.current_source() == "system"       # the inner request leaves nothing on the thread
    assert not any(db[n].count_documents({}) for n in ("conversations", "conversation_messages", "sandy_stm"))


def test_a_reply_that_ends_after_the_account_was_deleted_writes_nothing(env):
    _, db, _ = env
    db.sandy_users.insert_one({"_id": "u1", "email": "a@example.com"})
    _ask(env, uuid.uuid4().hex, during=lambda: account_delete.delete_account("u1"))
    left = {n: db[n].count_documents({"user_id": "u1"}) for n in (
        "conversations", "conversation_messages", "sandy_stm", "sandy_traces", "sandy_idle_life", "agent_turns")}
    assert not any(left.values()), left


def test_erasing_an_account_stops_the_reply_being_written(env):
    _, _, _ = env
    cid, seen = uuid.uuid4().hex, []
    began = datetime.now(timezone.utc)

    def during():
        watch = stops.Watch("u1", cid, began)
        threads.stop_all(appdb.get_db(), "u1")
        seen.append(watch())
        watch.close()
    _ask(env, cid, during=during)
    assert seen == [True]


def test_a_quick_new_message_does_not_use_up_the_stop_of_the_one_before(env):
    old = datetime.now(timezone.utc) - timedelta(seconds=3)
    watch = stops.Watch("u1", "c1", old)
    stops.request("u1", "c1", "لحظة")
    new = datetime.now(timezone.utc) + timedelta(milliseconds=5)
    assert stops.take("u1", "c1", since=new) is None        # the new message's turn ends first
    assert watch()                                          # and the old one still stops
    watch.close()
    assert stops.take("u1", "c1", since=old) == "لحظة"
    assert stops.take("u1", "c1", since=old) is None

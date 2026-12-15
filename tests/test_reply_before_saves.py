"""T2: the chat's `done` goes out before what the next turn reads is written, and the next
message waits for those writes, so it never reads a history without the turn before it."""
from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import mongomock
import pytest

from brain_fakes import A, ScriptedModel, brain_db, text_reply  # noqa: F401

from app.api import conversations_api as turns


@pytest.fixture()
def db():
    return mongomock.MongoClient().db


def test_a_saving_turn_holds_the_next_one_until_it_is_written(db):
    cmid = uuid.uuid4().hex
    assert turns.claim_turn(db, "u1", cmid) == ("new", None)
    assert turns.saving_turn(db, "u1", cmid)
    threading.Timer(0.3, lambda: turns.finish_turn(db, "u1", cmid, {"reply": "x"})).start()
    t0 = time.monotonic()
    assert turns.wait_for_saves(db, "u1") is True
    assert time.monotonic() - t0 >= 0.25


def test_nothing_saving_holds_nothing(db):
    t0 = time.monotonic()
    assert turns.wait_for_saves(db, "u1") is True
    assert time.monotonic() - t0 < 0.1
    # Another account's saving turn is not this one's.
    cmid = uuid.uuid4().hex
    turns.claim_turn(db, "u2", cmid)
    turns.saving_turn(db, "u2", cmid)
    assert turns.wait_for_saves(db, "u1", budget_s=0.2) is True


def test_a_worker_that_died_while_saving_holds_nothing(db):
    cmid = uuid.uuid4().hex
    turns.claim_turn(db, "u1", cmid)
    turns.saving_turn(db, "u1", cmid)
    old = datetime.now(timezone.utc) - timedelta(seconds=turns._SAVING_STALE_S + 1)
    turns._turns(db, "u1").update_one({}, {"$set": {"saving_at": old}})
    assert turns.wait_for_saves(db, "u1", budget_s=0.2) is True


def test_the_wait_has_a_budget(db):
    cmid = uuid.uuid4().hex
    turns.claim_turn(db, "u1", cmid)
    turns.saving_turn(db, "u1", cmid)
    t0 = time.monotonic()
    assert turns.wait_for_saves(db, "u1", budget_s=0.2) is False
    assert time.monotonic() - t0 < 1


def test_a_saving_turn_is_still_running_for_a_resend_and_a_rewind(db):
    cmid = uuid.uuid4().hex
    turns.claim_turn(db, "u1", cmid)
    turns.saving_turn(db, "u1", cmid)
    assert turns.claim_turn(db, "u1", cmid) == ("processing", None)
    assert turns.turn_running(db, "u1")


def test_the_next_message_reads_the_memory_the_turn_before_it_wrote(monkeypatch):
    """End to end: a stream answers, its memory write is slow, and the next message sent right
    after `done` runs only once that memory is written."""
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    from app.brain import loop
    from app.features import usage_store

    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    written, seen_at_start = [], []

    def slow_memory():
        time.sleep(0.4)
        written.append("first")

    def turn(message, **kw):
        seen_at_start.append(list(written))
        return {"final_response": "تمام", "pending_state": None,
                "writes": loop.Writes(memory=slow_memory if message == "أول" else (lambda: None))}
    monkeypatch.setattr(loop, "run_turn", turn)
    c = create_app(mongo_db=mongomock.MongoClient().db).test_client()
    h = {"Authorization": f"Bearer {make_token('user', user_id='u1')}"}
    resp = c.post("/api/agent/stream", json={"message": "أول", "client_msg_id": uuid.uuid4().hex},
                  headers=h, buffered=False)
    for chunk in resp.response:
        if b'"done": true' in chunk:
            assert written == []  # answered before its memory was written
            second = c.post("/api/agent", json={"message": "تاني", "client_msg_id": uuid.uuid4().hex},
                            headers=h)
            assert second.status_code == 200
    resp.close()
    assert seen_at_start == [[], ["first"]]


def test_what_the_answer_settles_waits_for_the_writes(brain_db, monkeypatch):  # noqa: F811
    """A draft's trial, the results told, the brief told: the next turn reads them, so they are
    written with the memory (`Writes.after`), not before the reply."""
    from app.brain import loop, tools_skills
    from app.utils.user_profiles import active_user_profile_context

    settled = []
    monkeypatch.setattr(tools_skills, "after_turn", lambda ctx, outcome: settled.append(outcome["text"]))
    with active_user_profile_context(A):
        state = loop.run_turn("مرحبا", user_id="userA", chat_id="userA", source="web",
                              pending_state=None, complete=ScriptedModel(text_reply("أهلين")),
                              deferred=True)
    assert settled == []
    state["writes"].after()
    assert settled == ["أهلين"]

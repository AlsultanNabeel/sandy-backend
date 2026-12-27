"""Chat send path: no POST round trip before a new chat's first token, and a
send retried after a network drop never runs the turn twice.

* The app picks a new chat's id itself; the first turn that names it creates
  the conversation for the caller — an id that already belongs to someone else
  is refused, never read or written.
* Each user message carries a `client_msg_id`; a duplicate is answered from the
  turn ledger instead of running the turn (and the meter) again.
"""
from __future__ import annotations

import json
import uuid

import mongomock
import pytest
from brain_fakes import chat_lines


@pytest.fixture()
def env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    from app.brain import loop
    from app.features import usage_store

    calls = []

    def fake_run_turn(message, **kw):
        calls.append((message, kw.get("conversation_id")))
        return {"final_response": f"رد على {message}"}

    monkeypatch.setattr(loop, "run_turn", fake_run_turn)
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)

    db = mongomock.MongoClient().db
    app = create_app(mongo_db=db)
    return app.test_client(), db, calls


def _h(uid):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def _sse_done(resp):
    events = [json.loads(line[len("data: "):])
              for line in resp.get_data(as_text=True).splitlines()
              if line.startswith("data: ")]
    return events[-1]


def test_duplicate_client_msg_id_does_not_run_the_turn_twice(env):
    c, _, calls = env
    body = {"message": "مرحبا", "client_msg_id": uuid.uuid4().hex}
    r1 = c.post("/api/agent", json=body, headers=_h("u1"))
    r2 = c.post("/api/agent", json=body, headers=_h("u1"))
    assert r1.status_code == r2.status_code == 200
    assert r2.get_json()["reply"] == r1.get_json()["reply"] == "رد على مرحبا"
    assert len(calls) == 1

    # The stream route shares the ledger and answers a retry with `done`.
    s = c.post("/api/agent/stream", json=body, headers=_h("u1"))
    done = _sse_done(s)
    assert done["done"] is True and done["reply"] == "رد على مرحبا"
    assert len(calls) == 1

    # Keys are per user: the same key from another account is its own turn.
    c.post("/api/agent", json=body, headers=_h("u2"))
    assert len(calls) == 2


def test_a_reply_with_unicode_line_ends_reaches_the_app_whole(env, monkeypatch):
    """The app's reader (`bytes.lines`) also ends a line on U+0085, U+2028 and U+2029: a reply
    holding one lost its `done` and failed on every retry."""
    c, _, _ = env
    from app.brain import loop
    words = "أول\u2028تاني\u2029تالت\x85رابع"
    monkeypatch.setattr(loop, "run_turn", lambda message, **kw: {"final_response": words})
    s = c.post("/api/agent/stream", json={"message": "x", "client_msg_id": uuid.uuid4().hex},
               headers=_h("u1"))
    done = _sse_done(s)   # `splitlines` ends a line on the same three
    assert done["done"] is True and done["reply"] == words


def test_duplicate_while_first_run_is_processing_is_not_rerun(env):
    c, db, calls = env
    from app.api.conversations_api import claim_turn

    cmid = uuid.uuid4().hex
    assert claim_turn(db, "u1", cmid) == ("new", None)  # a run in flight
    r = c.post("/api/agent", json={"message": "x", "client_msg_id": cmid}, headers=_h("u1"))
    assert r.status_code == 409 and r.get_json()["error"] == "still_processing"
    assert calls == []


def test_stream_retry_waits_for_the_first_run(env):
    c, db, calls = env
    from app.api.conversations_api import claim_turn, finish_turn

    cmid = uuid.uuid4().hex
    claim_turn(db, "u1", cmid)
    finish_turn(db, "u1", cmid, {"reply": "خلص", "role": "user"})
    done = _sse_done(c.post("/api/agent/stream",
                            json={"message": "x", "client_msg_id": cmid}, headers=_h("u1")))
    assert done == {"reply": "خلص", "role": "user", "done": True}
    assert calls == []


def test_another_users_conversation_id_is_refused(env):
    c, db, calls = env
    cid = uuid.uuid4().hex
    # u1 owns it (created implicitly by their first message).
    assert c.post("/api/conversations/%s/messages" % cid,
                  json={"role": "user", "text": "سر"}, headers=_h("u1")).status_code == 200

    for path in ("/api/agent", "/api/agent/stream"):
        r = c.post(path, json={"message": "hi", "conversation_id": cid}, headers=_h("u2"))
        assert r.status_code == 404, path
    r = c.post(f"/api/conversations/{cid}/messages",
               json={"role": "user", "text": "دخيل"}, headers=_h("u2"))
    assert r.status_code == 404
    assert c.get(f"/api/conversations/{cid}", headers=_h("u2")).status_code == 404
    assert calls == []

    doc = db.conversations.find_one({"_id": cid})
    assert doc["user_id"] == "u1" and [m["text"] for m in chat_lines(db, cid)] == ["سر"]
    assert db.conversations.count_documents({}) == 1


def test_first_message_creates_the_conversation_with_a_title(env):
    c, db, calls = env
    cid = uuid.uuid4().hex
    h = _h("u1")

    # The stream may land before the user message's append — either order works.
    done = _sse_done(c.post("/api/agent/stream",
                            json={"message": "خطة السفر", "conversation_id": cid,
                                  "client_msg_id": uuid.uuid4().hex}, headers=h))
    assert done["done"] is True
    assert calls == [("خطة السفر", cid)]
    assert c.post(f"/api/conversations/{cid}/messages",
                  json={"role": "user", "text": "خطة السفر"}, headers=h).status_code == 200
    assert c.post(f"/api/conversations/{cid}/messages",
                  json={"role": "sandy", "text": done["reply"]}, headers=h).status_code == 200

    items = c.get("/api/conversations", headers=h).get_json()["items"]
    assert [(i["id"], i["title"]) for i in items] == [(cid, "خطة السفر")]
    msgs = c.get(f"/api/conversations/{cid}", headers=h).get_json()["messages"]
    assert [(m["role"], m["text"]) for m in msgs] == [
        ("user", "خطة السفر"), ("sandy", "رد على خطة السفر")]

    # Append first, then the stream: still exactly one conversation.
    cid2 = uuid.uuid4().hex
    c.post(f"/api/conversations/{cid2}/messages",
           json={"role": "user", "text": "ثاني"}, headers=h)
    c.post("/api/agent", json={"message": "ثاني", "conversation_id": cid2}, headers=h)
    assert db.conversations.count_documents({"user_id": "u1"}) == 2


def test_malformed_conversation_id_is_refused(env):
    c, _, calls = env
    r = c.post("/api/agent", json={"message": "x", "conversation_id": "{$ne: 1}"},
               headers=_h("u1"))
    assert r.status_code == 404 and calls == []


def test_rewind_drops_the_last_reply_and_the_threads_memory_of_it(env, monkeypatch):
    c, db, _ = env
    import app.db as appdb
    from app.brain import stm
    appdb.configure(db)
    monkeypatch.setattr(stm, "_stm_index_ready", True)
    cid = uuid.uuid4().hex
    for role, text in [("user", "مرحبا"), ("sandy", "أهلين"), ("user", "شو الطقس؟"), ("sandy", "مشمس")]:
        c.post(f"/api/conversations/{cid}/messages", json={"role": role, "text": text}, headers=_h("u1"))
    stm.save(cid, "u1", "مرحبا", "أهلين")
    stm.save(cid, "u1", "شو الطقس؟", "مشمس")

    # Regenerate: the question stays, its answer goes.
    r = c.post(f"/api/conversations/{cid}/rewind", json={"keep_user": True}, headers=_h("u1"))
    assert r.get_json()["dropped"] == 1
    msgs = c.get(f"/api/conversations/{cid}", headers=_h("u1")).get_json()["messages"]
    assert [m["text"] for m in msgs] == ["مرحبا", "أهلين", "شو الطقس؟"]
    assert [t["content"] for t in stm.load(cid, "u1")] == ["مرحبا", "أهلين"]

    # Edit: the question goes too.
    r = c.post(f"/api/conversations/{cid}/rewind", json={}, headers=_h("u1"))
    msgs = c.get(f"/api/conversations/{cid}", headers=_h("u1")).get_json()["messages"]
    assert [m["text"] for m in msgs] == ["مرحبا", "أهلين"]
    # Not someone else's.
    assert c.post(f"/api/conversations/{cid}/rewind", json={}, headers=_h("u2")).status_code == 404
    appdb.reset()


# ── a send the app cut and sent again runs its tools once ────────────────────

@pytest.fixture()
def real_turn(monkeypatch):
    """The real brain behind the route, with a scripted model that logs one expense."""
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from brain_fakes import ScriptedModel, call, text_reply, tools_reply

    from app import db as appdb
    from app.api.server import create_app
    from app.blocks import entries, init_blocks
    from app.brain import model
    from app.features import usage_store

    db = mongomock.MongoClient().db
    appdb.configure(db)
    init_blocks(db)
    monkeypatch.setattr(entries, "embed_text", lambda text: None)
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)
    scripted = ScriptedModel(*[r for _ in range(4) for r in (
        tools_reply(call("remember", kind="expense", text="قهوة", data={"amount": 5})),
        text_reply("سجّلتها"))])
    monkeypatch.setattr(model, "complete", scripted)
    app = create_app(mongo_db=db)
    yield app.test_client(), db
    appdb.reset()


def _coffees(db):
    """Every run of the turn writes one more: a second run is a second row."""
    return db["sandy_entries"].count_documents({"text": "قهوة"})


def test_a_resent_stream_runs_its_tools_once(real_turn):
    c, db = real_turn
    body = {"message": "صرفت خمسة على قهوة", "client_msg_id": uuid.uuid4().hex}
    first = _sse_done(c.post("/api/agent/stream", json=body, headers=_h("u1")))
    again = _sse_done(c.post("/api/agent/stream", json=body, headers=_h("u1")))
    assert first["reply"] == again["reply"] and _coffees(db) == 1


def test_a_turn_that_fails_after_its_tools_ran_is_not_run_again(real_turn, monkeypatch):
    c, db = real_turn

    def _down(*a, **k):
        raise RuntimeError("database went away after the tools ran")

    monkeypatch.setattr("app.brain.future.due", _down)
    body = {"message": "صرفت خمسة على قهوة", "client_msg_id": uuid.uuid4().hex}
    c.post("/api/agent/stream", json=body, headers=_h("u1")).get_data()
    c.post("/api/agent/stream", json=body, headers=_h("u1")).get_data()
    c.post("/api/agent", json=body, headers=_h("u1"))
    assert _coffees(db) == 1, "the app's resend logged the coffee again"


def test_a_slow_turn_answers_before_herokus_thirty_seconds_and_lands_for_the_retry(env, monkeypatch):
    """Heroku drops a request silent for 30 s while the turn goes on: the plain route says it is
    still answering in time, and the turn it already paid for still finishes for the retry."""
    import threading

    from app.api import agent_api
    from app.brain import loop

    c, _, _ = env
    release = threading.Event()

    def slow_turn(message, **kw):
        release.wait(5)
        return {"final_response": "خلصت"}
    monkeypatch.setattr(loop, "run_turn", slow_turn)
    monkeypatch.setattr(agent_api, "ROUTE_BUDGET_S", 0.2)
    body = {"message": "بحث طويل", "client_msg_id": uuid.uuid4().hex}
    r = c.post("/api/agent", json=body, headers=_h("u1"))
    assert r.status_code == 504 and r.get_json()["error"] == "still_processing"
    assert r.get_json()["message"]
    release.set()
    for _ in range(50):
        again = c.post("/api/agent", json=body, headers=_h("u1"))
        if again.status_code == 200:
            break
        threading.Event().wait(0.05)
    assert again.status_code == 200 and again.get_json()["reply"] == "خلصت"


def test_retries_without_an_id_cannot_pile_up_paid_turns(env, monkeypatch):
    """Siri and the share sheet send no client_msg_id: after a 504 their retry is a new turn,
    so a user's turns still running are capped and the next one is refused before it is paid."""
    import threading

    from app.api import agent_api, answer_places
    from app.brain import loop
    from app.features import usage_store

    c, _, _ = env
    release = threading.Event()
    ran, charged = [], []

    def slow_turn(message, **kw):
        ran.append(message)
        release.wait(5)
        return {"final_response": "خلصت"}
    monkeypatch.setattr(loop, "run_turn", slow_turn)
    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: charged.append(a))
    monkeypatch.setattr(agent_api, "ROUTE_BUDGET_S", 0.2)
    codes = [c.post("/api/agent", json={"message": "بحث طويل"}, headers=_h("u1")).status_code
             for _ in range(answer_places.KIND_MAX["plain"] + 1)]
    other = c.post("/api/agent", json={"message": "بحث"}, headers=_h("u2")).status_code
    refused = c.post("/api/agent", json={"message": "بحث"}, headers=_h("u1"))
    release.set()
    assert codes == [504] * answer_places.KIND_MAX["plain"] + [429]
    assert refused.get_json()["error"] == "busy" and refused.get_json()["message"]
    assert other == 504, "another user was held back"
    assert len(ran) == answer_places.KIND_MAX["plain"] + 1
    assert len(charged) == len(ran), "a refused turn was charged"
    for _ in range(50):
        if c.post("/api/agent", json={"message": "هاي"}, headers=_h("u1")).status_code == 200:
            break
        threading.Event().wait(0.05)
    else:
        raise AssertionError("the cap outlived the turns")


def test_done_goes_out_before_the_memory_the_trace_and_the_ledger(env, monkeypatch):
    """With the ledger, `done` goes out first and the turn is marked saving; then what the next
    turn reads (memory, what the answer settled), the trace, and last the ledger, so a resend
    waits until everything is written and his next message waits on the saving mark."""
    import threading

    from app.brain import loop
    c, db, _ = env
    order, gate = [], threading.Event()

    def turn(message, **kw):
        assert kw.get("deferred") is True
        return {"final_response": "تمام", "pending_state": None,
                "writes": loop.Writes(memory=lambda: (gate.wait(5), order.append("memory")),
                                      after=lambda: (gate.wait(5), order.append("after")),
                                      trace=lambda: order.append("trace"))}
    monkeypatch.setattr(loop, "run_turn", turn)
    body = {"message": "مرحبا", "client_msg_id": uuid.uuid4().hex}
    resp = c.post("/api/agent/stream", json=body, headers=_h("u1"), buffered=False)
    for chunk in resp.response:
        if b'"done": true' in chunk:
            order.append("done")
            # Nothing is written yet: a resend now still waits, and so does his next message.
            assert db["agent_turns"].find_one({})["status"] == "saving"
            gate.set()
    resp.close()
    for _ in range(100):
        if db["agent_turns"].find_one({})["status"] == "done":
            break
        threading.Event().wait(0.02)
    assert order[0] == "done" and order[-1] == "trace" and sorted(order[1:3]) == ["after", "memory"]
    assert db["agent_turns"].find_one({})["status"] == "done"


def test_without_the_ledger_the_memory_is_written_before_done(env, monkeypatch):
    """No `client_msg_id`, no mark to hold the next turn on: written before `done`, as before."""
    from app.brain import loop
    c, _, _ = env
    order = []

    def turn(message, **kw):
        return {"final_response": "تمام", "pending_state": None,
                "writes": loop.Writes(memory=lambda: order.append("memory"),
                                      trace=lambda: order.append("trace"))}
    monkeypatch.setattr(loop, "run_turn", turn)
    resp = c.post("/api/agent/stream", json={"message": "مرحبا"}, headers=_h("u1"), buffered=False)
    for chunk in resp.response:
        if b'"done": true' in chunk:
            order.append("done")
    resp.close()
    assert order.index("memory") < order.index("done")

"""An erase stops what still runs for him before his rows go (B7b-07), and a robot that could
not be released keeps the account (B7b-06)."""
from __future__ import annotations

import threading

import mongomock
import pytest

from app import db as appdb
from app.api.voice_ws import calls
from app.features import account_delete, jobs, node_store
from test_voice_calls import _Socket, db, live  # noqa: F401


@pytest.fixture
def mine():
    d = mongomock.MongoClient().db
    d.sandy_users.insert_one({"_id": "u1", "email": "a@example.com"})
    appdb.configure(d)
    yield d
    appdb.reset()


@pytest.mark.parametrize("erase", [account_delete.delete_account, account_delete.wipe_account_data])
def test_his_work_and_his_calls_are_over_before_the_first_row_goes(mine, monkeypatch, erase):
    order = []
    monkeypatch.setattr(jobs, "stop_for", lambda uid: order.append(("jobs", uid)))
    monkeypatch.setattr(calls, "end_for", lambda uid: order.append(("calls", uid)), raising=False)
    monkeypatch.setattr(account_delete, "_erase_photo_blobs", lambda *a: order.append("rows") or 0)
    assert erase("u1")["ok"]
    assert order == [("jobs", "u1"), ("calls", "u1"), "rows"]


def test_an_open_call_ends_and_another_accounts_goes_on(live, monkeypatch):  # noqa: F811
    from app.api.voice_ws import live_dial, session as sess
    monkeypatch.setattr(sess, "_CALL_IDLE_S", 30.0)
    opened, really_open = threading.Event(), live_dial._open_live_session

    async def _open(*a, **kw):
        opened.set()
        return await really_open(*a, **kw)
    monkeypatch.setattr(sess, "_open_live_session", _open)
    other = calls.claim("u2", "app")
    ws = _Socket()
    t = threading.Thread(target=live, args=(ws, "8421"))
    t.start()
    assert opened.wait(calls.END_WAIT_S), "the call never opened"
    # True only once the call has let go of the account: what the erase waits for.
    assert calls.end_for("u1"), "the call was still closing when the erase gave up"
    t.join(calls.END_WAIT_S)
    assert not t.is_alive()
    assert not calls.told_to_end(other)
    calls.release("u2", other)
    assert calls.end_for("u2"), "a call that is over is still waited for"


def test_a_robot_that_was_not_released_keeps_the_account(monkeypatch):
    from app.api.auth_handlers import make_token
    from app.api.server import create_app
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    d = mongomock.MongoClient().db
    d.sandy_users.insert_one({"_id": "u1", "email": "a@example.com"})
    c = create_app(mongo_db=d).test_client()
    appdb.configure(d)
    answers = [{"ok": False, "error": "release_failed"}, {"ok": True}]
    monkeypatch.setattr(node_store, "list_nodes", lambda: [{"node_id": "n1"}])
    monkeypatch.setattr(node_store, "unpair_node", lambda n: answers.pop(0))
    r = c.delete("/api/account", json={"confirm": "DELETE"},
                 headers={"Authorization": f"Bearer {make_token('user', user_id='u1')}"})
    assert r.status_code == 500 and r.get_json()["error"] == "partial" and r.get_json()["message"]
    assert d.sandy_users.find_one({"_id": "u1"})
    # Signed in again, asking again finishes it.
    gen = d.sandy_users.find_one({"_id": "u1"}).get("token_gen", 0)
    r = c.delete("/api/account", json={"confirm": "DELETE"},
                 headers={"Authorization": f"Bearer {make_token('user', user_id='u1', gen=gen)}"})
    assert r.status_code == 200 and d.sandy_users.find_one({"_id": "u1"}) is None
    appdb.reset()

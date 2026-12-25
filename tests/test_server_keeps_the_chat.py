"""The server keeps a turn's two lines itself, once, and a rewind touches only the line it names
(December audit B3-01, I2-04, B3-02, I2-01)."""
from __future__ import annotations

import json
import uuid

import pytest
from brain_fakes import brain_db  # noqa: F401

from app.api import auth_handlers
from app.api import conversations_api as C
from app.api.server import create_app
from app.brain import loop, stm
from app.features import attachments



@pytest.fixture
def chat(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "s" * 40)
    monkeypatch.setattr("app.features.usage_store.check_and_record", lambda *a, **k: None)
    monkeypatch.setattr(C, "_generate_title_async", lambda *a: None)
    said = {}

    def turn(message, **kw):
        said["n"] = said.get("n", 0) + 1
        out = {"final_response": f"رد {said['n']}", "execution_result": {}, "shown": None, **said.get("more", {})}
        stm.save(kw["conversation_id"], kw["user_id"], message, out["final_response"],
                 msg_id=kw["client_msg_id"], effects=[{"line": message}])
        return out
    monkeypatch.setattr(loop, "run_turn", turn)
    client = create_app(mongo_db=brain_db).test_client()
    client.said, client.undone = said, []
    monkeypatch.setattr("app.blocks._base.undo", lambda effects, db: client.undone.extend(effects) or len(effects))
    client.db = brain_db
    client.his = {"Authorization": "Bearer " + auth_handlers.make_token("user", user_id="userA")}
    return client


def _new():
    return uuid.uuid4().hex


def _send(chat, cid, text="ضيف حليب", cmid=None, path="/api/agent/stream", **more):
    r = chat.post(path, headers=chat.his, json={"message": text, "conversation_id": cid,
                                                "client_msg_id": cmid or _new(), **more})
    r.get_data()
    return r


def _lines(chat, cid):
    got = chat.get(f"/api/conversations/{cid}", headers=chat.his).get_json() or {}
    return [(m["role"], m["text"]) for m in got.get("messages", [])]


def _wait(chat, cid, cmid):
    import time
    for _ in range(200):
        if C.turn_status(chat.db, "userA", cmid, cid)[0] == "done":
            return
        time.sleep(0.02)
    raise AssertionError("the turn never ended")


@pytest.mark.parametrize("path", ["/api/agent/stream", "/api/agent"])
def test_a_reply_the_app_never_got_is_in_the_conversation(chat, path):
    cid, cmid = _new(), _new()
    _send(chat, cid, cmid=cmid, path=path)
    _wait(chat, cid, cmid)
    assert _lines(chat, cid) == [("user", "ضيف حليب"), ("sandy", "رد 1")]


@pytest.mark.parametrize("with_id", [True, False], ids=["this app", "an older app"])
@pytest.mark.parametrize("app_first", [True, False])
def test_the_app_sending_the_same_lines_doubles_nothing(chat, with_id, app_first):
    cid, cmid = _new(), _new()
    mine = [{"role": "user", "text": "ضيف حليب", "client_msg_id": cmid},
            {"role": "sandy", "text": "رد 1", **({"client_msg_id": cmid} if with_id else {})}]

    def app_sends():
        for line in mine:
            assert chat.post(f"/api/conversations/{cid}/messages", headers=chat.his, json=line).status_code == 200
    if app_first:
        app_sends()
    _send(chat, cid, cmid=cmid)
    _wait(chat, cid, cmid)
    if not app_first:
        app_sends()
    assert _lines(chat, cid) == [("user", "ضيف حليب"), ("sandy", "رد 1")]


def test_the_same_words_twice_are_two_lines(chat):
    cid = _new()
    for _ in range(2):
        cmid = _new()
        _send(chat, cid, cmid=cmid)
        _wait(chat, cid, cmid)
    assert [r for r, _ in _lines(chat, cid)] == ["user", "sandy", "user", "sandy"]


def test_what_came_with_the_lines_is_kept_and_no_button(chat, monkeypatch):
    cid, cmid = _new(), _new()
    file = {"_id": _new(), "kind": "file", "name": "a.csv", "mime": "text/csv", "size": 3}
    monkeypatch.setattr(attachments, "for_message", lambda ids: [file] if ids else [])
    job = _new()
    chat.said["more"] = {"live": {"job": job}, "files": [{"id": _new(), "name": "b.csv"}]}
    _send(chat, cid, cmid=cmid, attachments=[file["_id"]])
    _wait(chat, cid, cmid)
    said, reply = chat.get(f"/api/conversations/{cid}", headers=chat.his).get_json()["messages"]
    assert said["attachments"] == [{"id": file["_id"], "kind": "file", "name": "a.csv"}]
    assert reply["attachments"][0]["name"] == "b.csv" and reply["live"] == {"job": job}


def test_a_stopped_reply_keeps_what_was_shown(chat):
    cid, cmid = _new(), _new()
    chat.said["more"] = {"shown": "رد"}
    _send(chat, cid, cmid=cmid)
    _wait(chat, cid, cmid)
    assert _lines(chat, cid)[-1] == ("sandy", "رد")
    # Stopped as the turn had already ended whole: the same.
    chat.said["more"], cmid = {}, _new()
    _send(chat, cid, text="تاني", cmid=cmid)
    _wait(chat, cid, cmid)
    chat.post(f"/api/conversations/{cid}/stop", headers=chat.his, json={"partial": "ر", "client_msg_id": cmid})
    assert _lines(chat, cid)[-1] == ("sandy", "ر")


def test_a_stop_of_a_line_she_never_got_leaves_the_reply_before_it_in_her_memory(chat):
    """The turn he stopped had not begun: her memory's last reply is another line's, and it was
    cut to what this one had shown."""
    cid, cmid = _new(), _new()
    _send(chat, cid, cmid=cmid)
    _wait(chat, cid, cmid)
    kept = {"role": "assistant", "content": "رد 1"}

    def last():
        doc = stm._stm_collection().find_one({}) or {}
        return {k: doc["history"][-1][k] for k in kept}
    assert last() == kept
    chat.post(f"/api/conversations/{cid}/stop", headers=chat.his, json={"partial": "", "client_msg_id": _new()})
    assert last() == kept
    chat.post(f"/api/conversations/{cid}/stop", headers=chat.his, json={"partial": "ر", "client_msg_id": cmid})
    assert last() != kept


def _rewind(chat, cid, **body):
    return chat.post(f"/api/conversations/{cid}/rewind", headers=chat.his, json=body).get_json()


def test_editing_a_line_that_never_arrived_undoes_nothing(chat):
    undone = chat.undone
    cid, first, second = _new(), _new(), _new()
    for text, cmid in (("أول", first), ("تاني", second)):
        _send(chat, cid, text=text, cmid=cmid)
        _wait(chat, cid, cmid)
    before = _lines(chat, cid)
    assert _rewind(chat, cid, keep_user=False, client_msg_id=_new())["dropped"] == 0
    assert _lines(chat, cid) == before and undone == []
    # Its own rewind, sent twice (the first answer was lost): one exchange goes.
    assert _rewind(chat, cid, keep_user=False, client_msg_id=second)["dropped"] == 2
    assert _rewind(chat, cid, keep_user=False, client_msg_id=second)["dropped"] == 0
    assert _lines(chat, cid) == before[:2] and undone == [{"line": "تاني"}]


def test_writing_it_again_keeps_the_question_once(chat):
    cid, cmid = _new(), _new()
    _send(chat, cid, cmid=cmid)
    _wait(chat, cid, cmid)
    C.say_in(chat.db, "userA", cid, "خلص الشغل")          # background work wrote after it
    assert _rewind(chat, cid, keep_user=True, client_msg_id=cmid)["dropped"] == 2
    again = _new()
    _send(chat, cid, cmid=again)
    _wait(chat, cid, again)
    assert _lines(chat, cid) == [("user", "ضيف حليب"), ("sandy", "رد 2")]


def test_an_edit_after_writing_it_again_undoes_the_new_answer(chat):
    cid, cmid, again = _new(), _new(), _new()
    _send(chat, cid, cmid=cmid)
    _wait(chat, cid, cmid)
    _rewind(chat, cid, keep_user=True, client_msg_id=cmid)
    chat.undone.clear()
    _send(chat, cid, cmid=again)
    _wait(chat, cid, again)
    assert _rewind(chat, cid, keep_user=False, client_msg_id=cmid) == {"ok": True, "dropped": 2, "undone": 1}
    assert _lines(chat, cid) == [] and chat.undone == [{"line": "ضيف حليب"}]


def test_a_conversation_that_cannot_be_written_never_costs_the_reply(chat, monkeypatch):
    from pymongo.errors import AutoReconnect

    def down(*a, **k):
        raise AutoReconnect("down")
    monkeypatch.setattr(C, "keep_line", down)
    r = _send(chat, _new())
    assert json.loads(r.get_data(as_text=True).split("data: ")[-1])["reply"] == "رد 1"

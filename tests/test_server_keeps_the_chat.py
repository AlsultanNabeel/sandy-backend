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
    monkeypatch.setattr(C.conversation_titles, "title_later", lambda *a: None)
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


# ── an older line edited: what came after it goes ───────────────────────────

def _talk(chat, cid, *texts):
    ids = []
    for text in texts:
        ids.append(_new())
        _send(chat, cid, text=text, cmid=ids[-1])
        _wait(chat, cid, ids[-1])
    return ids


def _remembered():
    return [t["content"] for t in (stm._stm_collection().find_one({}) or {})["history"]]


def test_editing_an_older_line_takes_it_and_all_after_it(chat):
    cid = _new()
    _, second, _ = _talk(chat, cid, "أول", "تاني", "تالت")
    C.say_in(chat.db, "userA", cid, "خلص الشغل")
    got = _rewind(chat, cid, client_msg_id=second, and_after=True)
    assert got == {"ok": True, "dropped": 5, "undone": 2}
    assert _lines(chat, cid) == [("user", "أول"), ("sandy", "رد 1")]
    assert _remembered() == ["أول", "رد 1"]
    assert chat.undone == [{"line": "تاني"}, {"line": "تالت"}]
    # The answer was lost and the app asks again: nothing more goes.
    assert _rewind(chat, cid, client_msg_id=second, and_after=True)["dropped"] == 0
    _talk(chat, cid, "بدل تاني")
    assert [t for _, t in _lines(chat, cid)] == ["أول", "رد 1", "بدل تاني", "رد 4"]


def test_the_first_line_edited_leaves_an_empty_conversation(chat):
    cid = _new()
    first, _ = _talk(chat, cid, "أول", "تاني")
    assert _rewind(chat, cid, client_msg_id=first, and_after=True)["dropped"] == 4
    assert _lines(chat, cid) == [] and _remembered() == []


def test_without_and_after_an_older_line_is_left_alone(chat):
    """An older app, or a screen that has not seen the newer lines: nothing of them goes."""
    cid = _new()
    first, _ = _talk(chat, cid, "أول", "تاني")
    assert _rewind(chat, cid, client_msg_id=first)["dropped"] == 0
    assert len(_lines(chat, cid)) == 4 and chat.undone == []


def test_a_line_memory_let_go_of_brings_back_what_came_before_it(chat):
    from app.brain import lang

    cid = _new()
    ids = _talk(chat, cid, *(f"سطر {i}" for i in range(14)))
    assert "سطر 1" not in _remembered()
    got = _rewind(chat, cid, client_msg_id=ids[1], and_after=True)
    assert got["dropped"] == 26 and got["kept"] in lang.PHRASES["rewind_kept_old"].values()
    assert _remembered() == ["سطر 0", "رد 1"]


def test_a_summary_and_a_question_from_what_is_gone_go_with_it(chat):
    from app.blocks import entries
    from app.utils.user_profiles import active_user_profile_context, as_user

    cid = _new()
    _, second = _talk(chat, cid, "أول", "تاني")
    with active_user_profile_context(as_user("userA")):
        entries.add("summary", "حكى عن تاني", {"thread_id": cid, "source_turns": 4}, embed=False)
        entries.add("summary", "محادثة تانية", {"thread_id": "other", "source_turns": 4}, embed=False)
    chat.db.sandy_pending_state.insert_one({"_id": f"userA:{cid}", "chat_id": "userA"})
    _rewind(chat, cid, client_msg_id=second, and_after=True)
    assert [d["text"] for d in chat.db.sandy_entries.find({"kind": "summary"})] == ["محادثة تانية"]
    assert chat.db.sandy_pending_state.count_documents({}) == 0


def test_another_users_line_is_never_taken(chat):
    cid = _new()
    first, _ = _talk(chat, cid, "أول", "تاني")
    other = {"Authorization": "Bearer " + auth_handlers.make_token("user", user_id="userB")}
    r = chat.post(f"/api/conversations/{cid}/rewind", headers=other, json={"client_msg_id": first, "and_after": True})
    assert r.status_code == 404 and len(_lines(chat, cid)) == 4

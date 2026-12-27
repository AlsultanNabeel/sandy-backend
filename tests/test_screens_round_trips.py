"""What a turn, a call and the app's screens wait on, in round trips one after another
(`round_trips`): reads that need nothing of one another go together, and the words the model is
told stay the same ones."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone

import pytest
from brain_fakes import A, ScriptedModel, brain_db, text_reply  # noqa: F401
from round_trips import in_a_row, slow_db

from app import notify
from app.blocks import entries, items
from app.brain import loop
from app.features import allowance, chat_lines, day_brief, hub, users_store
from app.utils import request_cache
from app.utils.user_profiles import active_user_profile_context

_SWITCHES = "brief browser connections hub jobs rules skills suggestions tasks".split()


@pytest.fixture
def on(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", json.dumps({n: "all" for n in _SWITCHES}))
    return brain_db


def _waited(monkeypatch, run):
    """The trips ``run`` waits on in a row, his account row read before it as at sign-in."""
    out = []
    with active_user_profile_context(A), request_cache.scope(), slow_db(monkeypatch) as trips:
        users_store.get_user("userA")
        return in_a_row(trips, lambda: out.append(run())), out[0], trips.calls


def test_the_hub_waits_on_one_trip(on, monkeypatch):
    with active_user_profile_context(A):
        notify.deliver("t1", "مراقبة الأسعار", "نزل السعر", "ar", {}, [], [], "")
    waited, got, calls = _waited(monkeypatch, lambda: hub.read("userA"))
    assert [i["kind"] for i in got["results"]] == ["result"] and got["count"] == 1
    assert waited < 2.5, (waited, calls)  # one read a section's kind, some with a second


def test_a_section_that_cannot_be_read_leaves_the_others(on, monkeypatch):
    from pymongo.errors import PyMongoError

    def broken(*_a, **_k):
        raise PyMongoError("away")
    with active_user_profile_context(A):
        notify.deliver("t1", "مراقبة الأسعار", "نزل السعر", "ar", {}, [], [], "")
        monkeypatch.setattr("app.brain.pending.waiting", broken)
        got = hub.read("userA")
    assert got["waiting"] == [] and [i["kind"] for i in got["results"]] == ["result"]


def test_what_an_earlier_test_left_running_is_not_counted(on, monkeypatch):
    with slow_db(monkeypatch) as trips:
        def block():
            left = threading.Thread(target=lambda: on["sandy_push_tokens"].find_one({}))   # no context of ours
            left.start()
            left.join()
            on["conversations"].find_one({})
        assert in_a_row(trips, block) == 1 and trips.calls == [("conversations", "find_one")]


def test_a_conversations_page_reads_its_lines_beside_its_row(on, monkeypatch):
    from app.api.auth_handlers import make_token
    from app.api.conversations_api import ensure_conversation
    from app.api.server import create_app
    monkeypatch.setenv("JWT_SECRET", "s" * 40)
    ensure_conversation(on, "userA", "c" * 32)
    chat_lines.add(on, "userA", "c" * 32, {"role": "user", "content": "مرحبا"})
    client = create_app(mongo_db=on).test_client()
    headers = {"Authorization": f"Bearer {make_token('user', user_id='userA')}"}
    with slow_db(monkeypatch) as trips:
        out = []
        waited = in_a_row(trips, lambda: out.append(client.get(f"/api/conversations/{'c' * 32}", headers=headers)))
    assert [m["content"] for m in out[0].get_json()["messages"]] == ["مرحبا"]
    # His account at sign-in, then his lines beside the row.
    assert waited <= 2 and len(trips.calls) == 3, (waited, trips.calls)
    assert client.get(f"/api/conversations/{'d' * 32}", headers=headers).status_code == 404


def test_a_greetings_brief_is_read_beside_the_prompt(on, monkeypatch):
    now = datetime.now(timezone.utc)
    with active_user_profile_context(A):
        items.add("tasks", "قسط السيارة", due=now - timedelta(hours=30))
        entries.add("fact", "بحب القهوة السادة", {})
        notify.deliver("t1", "مراقبة الأسعار", "نزل السعر", "ar", {}, [], [], "")
        alone = day_brief.brief_block(day_brief.compose("userA"))
    model = ScriptedModel(text_reply("صباح النور"))
    began = []

    def first(messages, tools, on_text=None):
        began.append(messages)
        return model(messages, tools, on_text=on_text)
    composed = []
    real = day_brief.compose
    monkeypatch.setattr(day_brief, "compose", lambda *a, **k: composed.append(1) or real(*a, **k))
    with active_user_profile_context(A):
        loop.run_turn("صباح الخير", user_id="userA", chat_id="userA", pending_state=None, complete=first)
    changing = began[0][-2]["content"]
    assert composed == [1] and alone and alone.strip() in changing
    assert changing.count("نزل السعر") == 1  # the brief holds the result: it is told once
    assert "القهوة السادة" in began[0][0]["content"]


def test_the_turns_first_reads_go_with_each_other(on, monkeypatch):
    waited, (trials, step), calls = _waited(monkeypatch, lambda: [f.result() for f in loop.at_once(
        *loop.first_reads("شو أخبارك اليوم", "userA", "c1"))])
    assert trials == [] and callable(step)
    assert waited <= 1, (waited, calls)


def test_reads_handed_to_the_turn_are_not_made_again(on, monkeypatch):
    monkeypatch.setattr(loop, "first_reads", lambda *a: pytest.fail("read again"))
    with active_user_profile_context(A):
        state = loop.run_turn("كيفك", user_id="userA", chat_id="userA", pending_state=None, history=[],
                              trials=[], complete=ScriptedModel(text_reply("منيحة")))
    assert state["final_response"] == "منيحة"


def test_a_call_reads_the_allowance_once(on, monkeypatch):
    from app.api.voice_ws import memory
    monkeypatch.setattr(allowance, "limit_for", lambda uid: 1.0)
    monkeypatch.setattr(allowance, "_row", lambda uid: rows.append(uid) or {"usd": 2.0})
    rows = []
    with active_user_profile_context(A):
        said = memory._allowance_lines("userA")
    assert rows == ["userA"] and memory.essentials.NOTE in said


def test_a_turns_two_lines_are_kept_in_a_few_trips(on, monkeypatch):
    from app.api import conversations_api as C
    C.ensure_conversation(on, "userA", "c" * 32)
    chat_lines.newest(on, "userA", "c" * 32, 1)     # its indexes are made on the first use
    on["conversations"].update_one({"_id": "c" * 32}, {"$set": {"title": "سلام", "title_generated": True}})
    with slow_db(monkeypatch) as trips:
        for _ in range(2):      # the second changes nothing: each line is kept once
            waited = in_a_row(trips, lambda: C.keep_turn(on, "userA", "c" * 32, "message-1", "مرحبا", [],
                                                         {"reply": "أهلين"}, None))
            assert waited <= 10, (waited, trips.calls)
    lines = chat_lines.newest(on, "userA", "c" * 32, 9)
    assert [(r["role"], r["text"]) for r in lines] == [("user", "مرحبا"), ("sandy", "أهلين")]
    assert lines[1]["reply_to"] == lines[0]["client_msg_id"] == "message-1"


def test_a_line_makes_its_conversation_and_never_in_anothers(on):
    from app.api import conversations_api as C
    assert C.keep_line(on, "userA", "e" * 32, "user", "مرحبا", cmid="message-1")
    assert not C.keep_line(on, "userB", "e" * 32, "user", "مرحبا", cmid="message-2")
    assert not C.keep_line(on, "userA", "no", "user", "مرحبا")
    assert [r["text"] for r in chat_lines.newest(on, "userA", "e" * 32, 9)] == ["مرحبا"]


def test_a_long_list_comes_in_one_trip(on, monkeypatch):
    import mongomock

    from app.utils.tenant_db import scoped
    asked = []
    monkeypatch.setattr(mongomock.collection.Cursor, "batch_size",
                        lambda self, count: asked.append(count) or self)
    with active_user_profile_context(A):
        items.add("tasks", "اشتري خبز")
        asked.clear()
        assert len(list(scoped(on, "sandy_items").find({}).limit(200))) == 1
    # The driver's own first batch is 101 rows: a list of two hundred was two trips.
    assert asked and min(asked) > 200


def test_his_pages_read_his_devices_beside_them(on, monkeypatch):
    from app.features import screen_layout
    waited, doc, calls = _waited(monkeypatch, lambda: screen_layout.get("userA"))
    assert doc["pages"] and waited <= 1, (waited, calls)

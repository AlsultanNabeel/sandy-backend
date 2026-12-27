"""Small faults of the server found by the December audit, each with the case that showed it."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pytest
from brain_fakes import A, B, ScriptedModel, brain_db, on_node, text_reply  # noqa: F401

from app.brain import future, lang, loop
from app.integrations.robot_link import Sent
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def c(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    from app.api.server import create_app
    app = create_app(mongo_db=brain_db)
    app.config["PROPAGATE_EXCEPTIONS"] = False
    return app.test_client()


def _h(uid="userA", language="ar"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}", "X-Lang": language}


def test_a_photo_in_the_message_brings_the_photo_tools_from_the_first_step(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setattr("app.features.photo_album._gridfs", object())     # the album is up
    from app.features import attachments
    with active_user_profile_context(A):
        photo = attachments.save(b"\xff\xd8jpeg", "cat.jpg", "image/jpeg")
        model = ScriptedModel(text_reply("حلوة"))
        loop.run_turn("شو رأيك؟", user_id="userA", chat_id="userA",
                      attachments=attachments.for_message([photo["id"]]), complete=model)
        bare = ScriptedModel(text_reply("بشو؟"))
        loop.run_turn("شو رأيك؟", user_id="userA", chat_id="userA", conversation_id="other", complete=bare)
    assert "photo_keep" in model.tool_names[0] and "photo_keep" not in bare.tool_names[0]


@pytest.mark.parametrize("language, word", [("ar", "رسالة منك لنفسك"), ("en", "A message from you to yourself")])
def test_a_message_to_himself_comes_in_the_conversations_language(brain_db, language, word):  # noqa: F811
    from app.blocks import schedules
    now = datetime.now(timezone.utc)
    with active_user_profile_context(A), lang.using(language):
        schedules.add(future.KIND, "xyz", now + timedelta(seconds=1), {})
        text, _ = future.due(now + timedelta(minutes=1))
    assert word in text and "xyz" in text


@pytest.mark.parametrize("language, word", [("ar", "اكتب"), ("en", "Write")])
def test_a_refused_item_says_why_in_his_language(c, language, word):
    r = c.post("/api/items", json={"list": "tasks", "text": ""}, headers=_h(language=language))
    assert r.status_code == 400 and word in r.get_json()["message"]


@pytest.mark.parametrize("body", [[1, 2], 7, "words", {"message": 5}, {"message": ["x"]}])
@pytest.mark.parametrize("method, path", [("POST", "/api/agent"), ("POST", "/api/agent/stream"),
                                          ("PATCH", "/api/conversations/nope"),
                                          ("POST", "/api/conversations/nope/messages"),
                                          ("POST", "/api/auth/email/login")])
def test_an_odd_body_never_breaks_a_route(c, monkeypatch, method, path, body):
    monkeypatch.setattr(loop, "run_turn", lambda m, **k: {"final_response": "ok"})
    r = c.open(path, method=method, json=body, headers=_h())
    assert r.status_code < 500 and "html" not in r.content_type


def test_a_crash_answers_in_json(c, monkeypatch):
    monkeypatch.setattr("app.blocks.items.list_items", lambda *a, **k: 1 / 0)
    r = c.get("/api/items?list=tasks", headers=_h())
    assert r.status_code == 500 and r.get_json() == {"error": "server_error"}


def test_a_title_is_cut(c, brain_db):  # noqa: F811
    cid = uuid.uuid4().hex
    brain_db.conversations.insert_one({"_id": cid, "user_id": "userA", "title": "", "messages": []})
    c.patch(f"/api/conversations/{cid}", json={"title": "x" * 5000}, headers=_h())
    assert len(brain_db.conversations.find_one({"_id": cid})["title"]) == 200


def test_the_token_is_read_from_the_header_only(c):
    token = _h()["Authorization"].removeprefix("Bearer ")
    assert c.get("/api/items?list=tasks", json={"token": token}).status_code == 401


def test_the_calls_instruction_version_moves_after_the_commit(brain_db, monkeypatch):  # noqa: F811
    from app.utils import tenant_version as tv
    before = tv.version_for("userA")
    with tv.after_commit():
        tv.bump_for("userA", collection="sandy_entries")
        with tv.after_commit():                 # a write inside a bigger transaction
            tv.bump_for("userA", collection="sandy_entries")
        assert tv.version_for("userA") == before
    assert tv.version_for("userA") == before + 1


def test_a_rows_transaction_holds_the_bump_until_it_is_kept(brain_db, monkeypatch):  # noqa: F811
    from app.blocks import _base
    from app.utils import tenant_version as tv
    seen = []

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            seen.append(("closed", tv.version_for("userA")))

        def with_transaction(self, body):
            return body(self)
    monkeypatch.setattr(_base, "_mock", lambda client: False)
    monkeypatch.setattr(_base, "_client", lambda handle: NS(start_session=Session))
    before = tv.version_for("userA")
    _base._in_transaction(None, lambda s: tv.bump_for("userA", collection="sandy_entries"))
    assert seen == [("closed", before)] and tv.version_for("userA") == before + 1


def test_a_room_put_back_with_the_robot_off_can_be_put_back_later(brain_db, monkeypatch):  # noqa: F811
    from app.features import device_store, scene_store
    link = {"up": True}
    monkeypatch.setattr("app.integrations.robot_link.get_robot_link", lambda: NS(
        send_to_device=lambda address, payload: Sent(True) if link["up"] else Sent(False, "offline")))
    with active_user_profile_context(A):
        device_store.add_device("lamp", "الضو", "switch", on_node("lamp"))
        device_store.set_state("lamp", "on")
        scene_store.add_scene("sleep", actions=[{"device": "lamp", "value": "off"}])
        scene_store.apply_scene("sleep")
        link["up"] = False
        assert scene_store.restore_room()["sent"] == 0
        link["up"] = True
        assert scene_store.restore_room()["sent"] == 1
        assert scene_store.restore_room() == {"ok": False, "error": "nothing_kept"}


def test_the_actions_of_a_scene_that_is_not_there_are_refused(brain_db):  # noqa: F811
    from app.features import scene_store
    with active_user_profile_context(A):
        assert scene_store.set_scene_actions("nope", []) == {"ok": False, "error": "not_found"}


def test_her_places_full_with_others_work_is_not_called_his(brain_db, monkeypatch):  # noqa: F811
    from app.features import jobs
    full = NS(acquire=lambda blocking: False)
    monkeypatch.setattr(jobs, "_SLOTS", full)
    now = datetime.now(timezone.utc)
    brain_db.sandy_jobs.insert_many([{"_id": f"j{i}", "user_id": "userA", "title": "x", "status": jobs.RUNNING,
                                      "created_at": now, "beat_at": now} for i in range(2)])

    def code(profile):
        with active_user_profile_context(profile), pytest.raises(jobs.Busy) as busy:
            jobs.start("compare", "t", user_id=profile["chat_id"], thread_id="t", source="chat", language="en")
        return busy.value.code
    assert code(A) == "too_many" and code(B) == "busy"


def test_a_day_told_from_a_row_is_his_day_not_londons():
    """What he wrote at one in the morning in Cairo carried the day before, in her memory's
    lines, in his message to himself and on his photos."""
    from app.brain import context_memory, tools_photos
    at = datetime(2026, 12, 24, 23, 0, tzinfo=timezone.utc)
    assert "2026-12-25" in context_memory.entry_line({"kind": "journal", "at": at, "text": "رحنا عالبحر"})
    assert future._line({"text": "xyz", "created_at": at}) == "(2026/12/25): xyz"
    assert tools_photos.photo_row({"_id": "p", "created_at": at.isoformat()})["date"] == "2026-12-25"
    assert future._line({"text": "xyz"}) == "xyz" and tools_photos.photo_row({"_id": "p"})["date"] == ""


def test_times_her_tools_read_are_on_his_clock(brain_db, monkeypatch):  # noqa: F811
    """A robot that restarted at one at night, a task's result, a talk she listened to, the last
    word on someone: each came to her as London's hour, and she said it as his."""
    from app import notify
    from app.brain import tools_idle, tools_listen, tools_people, tools_robot_events, tools_tasks
    at, his = datetime(2026, 12, 24, 23, 0, tzinfo=timezone.utc), "2026-12-25 01:00"
    ctx = NS(user_id="userA")
    monkeypatch.setattr(tools_robot_events.RE, "recent", lambda **_: [{"at": at.isoformat(), "kind": "boot"}])
    assert tools_robot_events.robot_events({}, ctx)["events"][0]["at"] == his
    monkeypatch.setattr(tools_people, "offered", lambda uid: True)
    monkeypatch.setattr(tools_people, "_one", lambda args: (
        {"name": "x", "relation": "", "work": "", "notes": [], "last": {"at": at.replace(tzinfo=None)}}, None))
    assert tools_people.person_recall({}, ctx)["person"]["last_at"] == his
    monkeypatch.setattr(tools_tasks, "offered", lambda uid: True)
    monkeypatch.setattr(tools_tasks, "_one", lambda args: {"row": {"id": "t"}})
    monkeypatch.setattr(notify, "of_task", lambda *a, **k: [{"title": "x", "at": at}])
    assert tools_tasks.task_list({"id": "t"}, ctx)["results"][0]["at"] == his
    assert tools_listen._row({"_id": "l", "started_at": at})["started_at"] == his
    monkeypatch.setattr(tools_idle, "offered", lambda uid: True)
    monkeypatch.setattr(tools_idle.idle_life, "configure", lambda **_: None)
    monkeypatch.setattr(tools_idle.idle_life, "settings", lambda uid: {"muted_until": at})
    assert tools_idle.idle_moves({"action": "mute"}, ctx)["muted_until"] == his

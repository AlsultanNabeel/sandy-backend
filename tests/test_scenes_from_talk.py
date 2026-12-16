"""Saving and deleting a scene from the chat and the call (`tools_world.scene_save`,
`scene_delete`).

Until 16 Dec 2026 only the app could make or delete a scene; she could only apply one. Both
tools are behind the `scenes` switch like `scene_apply`, save only devices he has, and never
touch another account's scenes.
"""
from __future__ import annotations

import pytest
from brain_fakes import A, B, brain_db, on_node  # noqa: F401 (fixture)

from app.brain import honesty, tools
from app.brain.ctx import TurnCtx
from app.features import device_store, scene_store
from app.utils.user_profiles import active_user_profile_context


@pytest.fixture
def on(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", '{"scenes": "all"}')
    with active_user_profile_context(A):
        device_store.add_device("lamp", "الضو", "dimmer", on_node("lamp"))
        device_store.add_device("ac", "المكيف", "switch", on_node("ac"))
    yield brain_db


def _run(name, user=A, **args):
    with active_user_profile_context(user):
        return tools.execute(name, args, TurnCtx(user_id=user["chat_id"], message="x"))


def _scene(name, user=A):
    with active_user_profile_context(user):
        return scene_store.get_scene(name)


def test_offered_only_with_the_switch(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    chat = {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert not {"scene_save", "scene_delete"} & chat
    monkeypatch.setenv("SANDY_FLAGS", '{"scenes": "all"}')
    assert {"scene_save", "scene_delete"} <= {s["function"]["name"] for s in tools.openai_tools("u1")}
    assert {"scene_save", "scene_delete"} <= {d["name"] for d in tools.declarations("u1")}


def test_switch_off_refuses(brain_db, monkeypatch):  # noqa: F811
    monkeypatch.setenv("SANDY_FLAGS", "{}")
    r = _run("scene_save", name="نوم", actions=[{"device": "lamp", "value": "off"}])
    assert r == {"ok": False, "error": "scenes_off"}
    assert _run("scene_delete", name="نوم") == {"ok": False, "error": "scenes_off"}


def test_a_new_name_saves_a_scene_the_app_lists(on):
    r = _run("scene_save", name="نوم", actions=[{"device": "lamp", "value": "off"},
                                                 {"device": "AC", "value": "on", "for_min": 60}])
    assert r["ok"] and r["reply"]
    sc = _scene("نوم")
    assert sc["label"] == "نوم"
    assert sc["actions"] == [{"device": "lamp", "value": "off"},
                             {"device": "ac", "value": "on", "for_min": 60, "then": "off"}]


def test_the_same_name_replaces_its_actions(on):
    first = _run("scene_save", name="فيلم", actions=[{"device": "lamp", "value": "20"}])
    r = _run("scene_save", name="فيلم", actions=[{"device": "lamp", "value": "5"}])
    assert r["ok"] and r["reply"] != first["reply"]   # «changed», not «saved» again
    assert _scene("فيلم")["actions"] == [{"device": "lamp", "value": "5"}]


def test_a_device_he_does_not_have_saves_nothing(on):
    r = _run("scene_save", name="نوم", actions=[{"device": "lamp", "value": "off"},
                                                 {"device": "tv", "value": "off"}])
    assert not r["ok"] and "tv" in r["reply"]
    assert _scene("نوم") is None


def test_no_actions_saves_nothing(on):
    assert not _run("scene_save", name="نوم", actions=[])["ok"]
    assert not _run("scene_save", name="", actions=[{"device": "lamp", "value": "off"}])["ok"]
    assert _scene("نوم") is None


def test_delete_removes_it_and_keeps_what_it_held(on):
    _run("scene_save", name="نوم", actions=[{"device": "lamp", "value": "off"}])
    r = _run("scene_delete", name="نوم")
    assert r["ok"] and r["actions"] == [{"device": "lamp", "value": "off"}]
    assert _scene("نوم") is None
    r = _run("scene_delete", name="نوم")
    assert not r["ok"] and r["reply"]


def test_another_account_never_sees_or_deletes_it(on):
    _run("scene_save", name="نوم", actions=[{"device": "lamp", "value": "off"}])
    assert _scene("نوم", user=B) is None
    assert not _run("scene_delete", user=B, name="نوم")["ok"]
    assert _scene("نوم") is not None
    # B has no lamp: his save of the same scene is refused, not borrowed from A.
    assert not _run("scene_save", user=B, name="نوم", actions=[{"device": "lamp", "value": "off"}])["ok"]


def test_her_saying_it_is_backed():
    assert "scene_save" in honesty.BACKED_BY["add"] and "scene_delete" in honesty.BACKED_BY["delete"]

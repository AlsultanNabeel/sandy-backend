"""Scenes behind the `scenes` switch (14 Dec 2026, the owner's word after the design review).

The seven scenes were left from boards that are gone, and «شغّل» did nothing real. Off (the
default), nothing offers or starts a scene: the chat's and the call's tools, the prompt's lines,
a focus session's start and end scene. The code and the stored scenes stay, and `/api/features`
tells the app, which hides them.
"""
from __future__ import annotations

import pytest
from brain_fakes import A, brain_db  # noqa: F401 — fixture

from app.api.voice_ws import tools as voice_tools
from app.brain import context, tools
from app.brain.ctx import TurnCtx
from app.features import focus_store, scene_store
from app.utils.user_profiles import active_user_profile_context

SCENE_TOOLS = {"scene_apply", "room_restore"}


def _names(specs):
    return {s["function"]["name"] for s in specs}


def test_off_by_default_the_model_is_never_offered_a_scene(monkeypatch):
    monkeypatch.delenv("SANDY_FLAGS", raising=False)
    assert not SCENE_TOOLS & _names(tools.openai_tools("userA"))
    assert not SCENE_TOOLS & {d["name"] for d in tools.declarations("userA")}
    # The device tools stay.
    assert {"device_control", "device_state"} <= _names(tools.openai_tools("userA"))


def test_on_for_one_account_only(monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"scenes": ["userA"]}')
    assert SCENE_TOOLS <= _names(tools.openai_tools("userA"))
    assert SCENE_TOOLS <= {d["name"] for d in tools.declarations("userA")}
    assert not SCENE_TOOLS & _names(tools.openai_tools("userB"))


def test_off_the_tools_refuse_even_when_called(monkeypatch):
    monkeypatch.delenv("SANDY_FLAGS", raising=False)
    called = []
    monkeypatch.setattr(scene_store, "apply_scene", lambda name: called.append(name) or {"ok": True})
    monkeypatch.setattr(scene_store, "restore_room", lambda: called.append("restore") or {"ok": True})
    ctx = TurnCtx(user_id="userA", message="جهّزي الغرفة للنوم")
    assert tools.execute("scene_apply", {"name": "sleep"}, ctx)["ok"] is False
    assert tools.execute("room_restore", {}, ctx)["ok"] is False
    assert called == []


def test_the_prompt_names_scenes_only_with_the_switch(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.delenv("SANDY_FLAGS", raising=False)
    with active_user_profile_context(A):
        off = context.build_system("userA", "مرحبا")
    assert "scene_apply" not in str(off)
    monkeypatch.setenv("SANDY_FLAGS", '{"scenes": ["userA"]}')
    with active_user_profile_context(A):
        on = context.build_system("userA", "مرحبا")
    assert "scene_apply" in str(on)


def test_the_call_names_scenes_only_with_the_switch(monkeypatch):
    monkeypatch.delenv("SANDY_FLAGS", raising=False)
    assert "scene_apply" not in voice_tools._DEVICE_RULES
    assert "scene_apply" in voice_tools._SCENE_RULES


@pytest.fixture
def applied(brain_db, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(scene_store, "apply_scene", lambda name: seen.append(name) or {})
    with active_user_profile_context(A):
        yield seen


def test_focus_starts_and_ends_no_scene_when_off(applied, monkeypatch):
    monkeypatch.delenv("SANDY_FLAGS", raising=False)
    assert focus_store.start_focus(focus_min=25, scene="study", end_scene="relax")["ok"]
    assert focus_store.stop_focus(completed=True)["ok"]
    assert applied == []


def test_focus_scenes_run_with_the_switch(applied, monkeypatch):
    monkeypatch.setenv("SANDY_FLAGS", '{"scenes": ["userA"]}')
    assert focus_store.start_focus(focus_min=25, scene="study", end_scene="relax")["ok"]
    assert focus_store.stop_focus(completed=True)["ok"]
    assert applied == ["study", "relax"]


def test_features_tells_the_app(monkeypatch, brain_db):  # noqa: F811
    from app.api import features_api
    from flask import Flask
    from app.api.auth_handlers import make_token
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    monkeypatch.setenv("SANDY_FLAGS", '{"scenes": ["userA"]}')
    app = Flask(__name__)
    features_api.register_features_api(app)
    client = app.test_client()
    a = client.get("/api/features", headers={"Authorization": f"Bearer {make_token('user', 'userA')}"})
    b = client.get("/api/features", headers={"Authorization": f"Bearer {make_token('user', 'userB')}"})
    assert "scenes" in a.get_json()["on"]
    assert "scenes" not in b.get_json()["on"]

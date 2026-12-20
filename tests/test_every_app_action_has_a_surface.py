"""Every action the app can take is his from the chat and the call too, or says why not.

On 17 Dec 2026 teaching a remote's button turned out to be the app's alone, weeks after the
rule that every feature works from the app, the chat, a call and the robot: the inventory was
kept by feature (devices were «in the chat», so the remote's learn button was never looked at).
`brain/surfaces.py` now holds one line for each route the server has. These tests fail when a
route is added without one, when a line is left for a route that is gone, and when a line names
a tool that does not exist or is not offered in the chat, on the app's call and on the robot's.
"""
from __future__ import annotations

import importlib
import pkgutil

import mongomock
import pytest

from app.brain import surfaces, tools, voice

USER = "u1"


@pytest.fixture(scope="module")
def routes():
    import os
    os.environ.setdefault("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    app = create_app(mongo_db=mongomock.MongoClient().db)
    return {f"{m} {r.rule}" for r in app.url_map.iter_rules() for m in r.methods - {"HEAD", "OPTIONS"}}


@pytest.fixture
def everything_on(monkeypatch):
    """Every switch on for USER: what the chat and the calls offer then is the whole set."""
    import app.brain as brain
    from app.brain import tools_learning
    from app.features import scene_store
    for m in pkgutil.iter_modules(brain.__path__):
        if m.name.startswith("tools_"):
            mod = importlib.import_module(f"app.brain.{m.name}")
            if hasattr(mod, "offered"):
                monkeypatch.setattr(mod, "offered", lambda user_id: bool(user_id))
    monkeypatch.setattr(tools_learning, "weekly_offered", lambda user_id: bool(user_id))
    monkeypatch.setattr(scene_store, "offered", lambda user_id: bool(user_id))


def test_every_route_has_a_line(routes):
    missing = sorted(routes - set(surfaces.ACTIONS))
    assert not missing, ("a route with no line in brain/surfaces.py: add the tool that does it from "
                         f"talk, or say why it stays in the app: {missing}")


def test_no_line_for_a_route_that_is_gone(routes):
    assert not sorted(set(surfaces.ACTIONS) - routes)


def test_every_line_says_how_or_why():
    for route, (kind, what) in surfaces.ACTIONS.items():
        assert kind in (surfaces.TOOL, surfaces.STATE, surfaces.APP_ONLY), route
        assert what and (all(isinstance(n, str) and n for n in what) if kind == surfaces.TOOL
                         else isinstance(what, str) and len(what) > 10), route


def test_every_tool_named_is_offered_in_the_chat_and_on_both_calls(everything_on):
    chat = {s["function"]["name"] for s in tools.openai_tools(USER)}
    app_call = {d["name"] for d in voice.declarations(False, USER, True)}
    robot_call = {d["name"] for d in voice.declarations(True, USER, True)}
    for route, (kind, what) in surfaces.ACTIONS.items():
        if kind != surfaces.TOOL:
            continue
        for name in what:
            assert name in tools.HANDLERS, f"{route}: no tool {name}"
            for where, offered in (("chat", chat), ("app's call", app_call), ("robot's call", robot_call)):
                assert name in offered, f"{route}: {name} is not offered on the {where}"


def test_what_the_chat_has_every_call_has_too(everything_on):
    """The robot's only way in is its call, so nothing the chat can do is missing there."""
    chat = {s["function"]["name"] for s in tools.openai_tools(USER)}
    for end_call in (False, True):
        assert chat <= {d["name"] for d in voice.declarations(end_call, USER, True)}


def test_the_readable_table_has_every_route():
    import runpy
    from pathlib import Path
    render = runpy.run_path(str(Path(__file__).resolve().parent.parent / "scripts/feature_surfaces.py"))["render"]
    table = render()
    assert all(f"`{route}`" in table for route in surfaces.ACTIONS)

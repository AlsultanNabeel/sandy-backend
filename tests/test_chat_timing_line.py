"""Both chat routes log one `[timing]` line per request (`utils/turn_timing`), with every step of
the turn in it: the reads before the prompt, the prompt and its parts, each model call, each tool,
the checks after the reply, the moments the app feels, and the writes after `done`. A turn run
outside those routes (the call, a job) logs none."""
from __future__ import annotations

import json
import logging
import re
import time
import uuid

import pytest
from brain_fakes import A, ScriptedModel, brain_db, call, text_reply  # noqa: F401

from app.brain.model import Reply


def _h(uid="u1"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id=uid)}"}


def _lines(caplog, route, wait_s=3.0):
    """The route's timing lines; the stream's worker writes its line after `done`, so waited on."""
    deadline = time.monotonic() + wait_s
    while True:
        found = [r.getMessage() for r in caplog.records
                 if r.getMessage().startswith(f"[timing] route={route} ")]
        if found or time.monotonic() >= deadline:
            return found
        time.sleep(0.05)


def _figures(line):
    return dict(re.findall(r"(\S+?)=(\S+)", line))


@pytest.fixture()
def app_client(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 32)
    from app.api.server import create_app
    from app.brain import model
    from app.features import usage_store

    monkeypatch.setattr(usage_store, "check_and_record", lambda *a, **k: None)

    def use(scripted):
        monkeypatch.setattr(model, "complete", scripted)
    return create_app(mongo_db=brain_db).test_client(), use


def _lookup_then_answer():
    return ScriptedModel(Reply(text="ثانية بشوف", tool_calls=[call("recall", query="أكل")]),
                         text_reply("صرفت ٤٠٠ عالأكل."))


def test_the_stream_logs_every_step_once(app_client, caplog):
    c, use = app_client
    use(_lookup_then_answer())
    with caplog.at_level(logging.INFO):
        s = c.post("/api/agent/stream", headers=_h(),
                   json={"message": "قديش صرفت عالأكل هالشهر؟", "client_msg_id": uuid.uuid4().hex})
        events = [json.loads(line[6:]) for line in s.get_data(as_text=True).splitlines()
                  if line.startswith("data: ")]
        assert events[-1]["done"] is True
        lines = _lines(caplog, "stream")
    assert len(lines) == 1, lines
    figures = _figures(lines[0])
    for step in ("auth", "claim", "meter", "profile", "wait_saves", "load", "before_turn",
                 "fast_path", "brief", "prompt", "prompt.reads", "prompt.state", "prompt.memory",
                 "tools_spec", "tools", "tool.recall", "honesty", "lang_guard", "suggestion",
                 "after_reads", "parts", "saving_mark", "persist", "trace", "ledger", "other",
                 "first_text", "done", "total", "turn"):
        assert step in figures, (step, lines[0])
    # Two model calls, the lookup's and the answer's, each counted.
    assert figures["model"].endswith("x2")
    # The moments come in the order the app sees them.
    assert int(figures["first_text"]) <= int(figures["done"]) <= int(figures["total"])
    # The writes after `done` are timed after it: `persist` is written once `done` is out.
    assert lines[0].index("done=") < lines[0].index("persist=")


def test_the_plain_route_logs_its_line_too(app_client, caplog):
    c, use = app_client
    use(ScriptedModel(text_reply("أهلين")))
    with caplog.at_level(logging.INFO):
        r = c.post("/api/agent", json={"message": "هاي"}, headers=_h())
        assert r.status_code == 200
        lines = _lines(caplog, "agent")
    assert len(lines) == 1, lines
    figures = _figures(lines[0])
    assert {"auth", "load", "prompt", "model", "persist", "trace", "done", "other"} <= set(figures)
    assert "first_text" not in figures  # nothing is streamed on this route


def test_a_turn_outside_the_chat_routes_logs_no_line(brain_db, caplog):  # noqa: F811
    from app.brain import loop
    from app.utils.user_profiles import active_user_profile_context
    with caplog.at_level(logging.INFO), active_user_profile_context(A):
        loop.run_turn("مرحبا", user_id="userA", chat_id="userA", source="voice",
                      pending_state=None, complete=ScriptedModel(text_reply("أهلين")))
    assert not [r for r in caplog.records if r.getMessage().startswith("[timing]")]

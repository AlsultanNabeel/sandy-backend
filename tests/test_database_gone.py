"""With the database gone a request ends in seconds with a sentence, and what it could not read
of him is not lost without a word."""
from __future__ import annotations

import socket
import time

import pymongo
import pytest
from brain_fakes import brain_db  # noqa: F401
from pymongo.errors import AutoReconnect, ServerSelectionTimeoutError

from app.integrations import mongodb_store


@pytest.fixture
def c(monkeypatch, brain_db):  # noqa: F811
    monkeypatch.setenv("JWT_SECRET", "x" * 40)
    from app.api.server import create_app
    app = create_app(mongo_db=brain_db)
    app.config["PROPAGATE_EXCEPTIONS"] = False
    return app.test_client()


def _h(language="ar"):
    from app.api.auth_handlers import make_token
    return {"Authorization": f"Bearer {make_token('user', user_id='userA')}", "X-Lang": language}


def test_the_reads_of_one_request_share_the_wait_for_a_server(monkeypatch):
    monkeypatch.setattr(mongodb_store, "SERVER_SELECTION_MS", 1000)
    kept = {}
    monkeypatch.setattr(mongodb_store, "MongoClient",
                        lambda uri, **kw: kept.setdefault("client", _a_client(kw)))
    monkeypatch.setattr("pymongo.database.Database.command", lambda *a, **k: {"ok": 1})
    client = mongodb_store._connect_mongo("mongodb://x")
    t0 = time.monotonic()
    for _ in range(4):
        with pytest.raises((ServerSelectionTimeoutError, AutoReconnect)):
            client.db.c.find_one({})
    took = time.monotonic() - t0
    client.close()
    assert took < 4


def _a_client(kw):
    """On a port nobody listens on: every server is gone."""
    with socket.create_server(("127.0.0.1", 0)) as s:
        dead = s.getsockname()[1]
    kw = {k: v for k, v in kw.items() if k not in ("tls", "tlsCAFile")}
    return pymongo.MongoClient(f"mongodb://127.0.0.1:{dead}/?directConnection=true", **{**kw, "minPoolSize": 0})


def test_a_server_that_came_back_is_waited_for_in_full_again():
    class _Event:
        def __init__(self, *kinds):
            servers = {i: type("S", (), {"server_type_name": k}) for i, k in enumerate(kinds)}
            self.new_description = type("T", (), {"server_descriptions": lambda _s: servers})()
    watch, whole = mongodb_store._Watch(), mongodb_store.SERVER_SELECTION_MS / 1000
    assert watch.wait_s() == whole
    watch.description_changed(_Event("Unknown", "Unknown"))
    watch.gone_since -= 60
    assert watch.wait_s() == mongodb_store._GONE_WAIT_S
    watch.description_changed(_Event("Unknown", "RSSecondary"))      # one is there: an election
    assert watch.wait_s() == whole


@pytest.mark.parametrize("language, word", [("ar", "المشكلة من عندي"), ("en", "on my side")])
@pytest.mark.parametrize("where", ["app.blocks.items.list_items", "app.brain.lang.for_user"])
def test_a_request_with_no_database_says_so(c, monkeypatch, language, word, where):
    headers = _h(language)

    def gone(*_a, **_k):
        raise ServerSelectionTimeoutError("host.example:27017 refused")
    monkeypatch.setattr(where, gone)
    r = c.get("/api/items?list=tasks", headers=headers)
    assert r.status_code == 503 and word in r.get_json()["message"]
    assert "host.example" not in r.get_data(as_text=True)


@pytest.mark.parametrize("path", ["/api/agent", "/api/agent/stream"])
def test_a_line_longer_than_she_reads_is_refused_not_cut(c, monkeypatch, path):
    from app.brain import loop
    ran = []
    monkeypatch.setattr(loop, "run_turn", lambda m, **k: ran.append(m) or {"final_response": "ok"})
    r = c.post(path, json={"message": "كلمة " * 1400}, headers=_h())
    assert r.status_code == 413 and "رسالتين" in r.get_json()["message"] and not ran


@pytest.mark.parametrize("body", [{}, {"prompt": "قطة " * 600}])
def test_a_drawing_refused_says_why_in_words(c, body):
    r = c.post("/api/image", json=body, headers=_h())
    assert r.status_code in (400, 413) and r.get_json()["message"]


@pytest.mark.parametrize("path", ["/api/agent", "/api/items", "/api/people"])
def test_a_body_nested_past_reading_is_no_body(c, path):
    r = c.post(path, data="[" * 60_000, headers={**_h(), "Content-Type": "application/json"})
    assert 400 <= r.status_code < 500

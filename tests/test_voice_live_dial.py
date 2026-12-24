"""Opening Gemini Live: bounded, and a refusal that is not about the model stops the walk."""
from __future__ import annotations

import asyncio
import contextlib
import threading

import pytest

import app.api.voice_ws.live_dial as live_dial


class _Session:
    def __init__(self, fail=None):
        self.fail = fail

    async def send_realtime_input(self, **_):
        if self.fail:
            raise self.fail


class _Live:
    def __init__(self, *, hang=False, fail=None):
        self.hang, self.fail = hang, fail
        self.opened: list[str] = []

    def connect(self, *, model, config=None):
        @contextlib.asynccontextmanager
        async def _cm():
            self.opened.append(model)
            if self.hang:
                await asyncio.sleep(3600)
            yield _Session(self.fail)
        return _cm()


class _Client:
    def __init__(self, live, models=None):
        self.aio = type("_Aio", (), {"live": live})()
        if models is not None:
            self.models = models


@pytest.fixture(autouse=True)
def _three_candidates(monkeypatch):
    monkeypatch.setattr(live_dial, "live_model_candidates", lambda: ("m-a", "m-b", "m-c"))
    monkeypatch.setattr(live_dial, "pinned_live_model", lambda: "")
    monkeypatch.setattr(live_dial, "_PROBE_SETTLE_S", 0)


class _ApiError(Exception):
    def __init__(self, code, text):
        super().__init__(f"{code} None. {text}")
        self.code = code


def test_a_dial_that_hangs_is_cut_and_the_walk_stops(monkeypatch):
    monkeypatch.setattr(live_dial, "_DIAL_TIMEOUT_S", 0.2)
    live = _Live(hang=True)
    cm, session, name, err = asyncio.run(live_dial._open_live_session(_Client(live), None))
    assert name == "" and isinstance(err, TimeoutError)
    assert live.opened == ["m-a"], "waited on every candidate in turn"
    assert live_dial._REFUSAL_FRAME[live_dial._live_refusal(err)] == "live_timeout"


@pytest.mark.parametrize("err, kind, frame", [
    (_ApiError(1011, "You exceeded your current quota"), "quota", "live_quota"),
    (_ApiError(1008, "RESOURCE_EXHAUSTED"), "quota", "live_quota"),
    (_ApiError(429, "Too Many Requests"), "quota", "live_quota"),
    (_ApiError(1008, "API key not valid. Please pass a valid API key."), "key", "server_error"),
    (Exception("server rejected WebSocket connection: HTTP 403"), "key", "server_error"),
])
def test_quota_or_a_refused_key_is_not_a_model_refusal(err, kind, frame):
    live = _Live(fail=err)
    cm, session, name, last = asyncio.run(live_dial._open_live_session(_Client(live), None))
    assert name == "" and live.opened == ["m-a"], "every model was asked again"
    assert live_dial._live_refusal(last) == kind and live_dial._REFUSAL_FRAME[kind] == frame


def test_a_model_refusal_still_walks_on():
    live = _Live(fail=_ApiError(1007, "CONTENT_TYPE_AUDIO is not supported"))
    models = type("_M", (), {"list": staticmethod(lambda: [])})()
    cm, session, name, last = asyncio.run(live_dial._open_live_session(_Client(live, models), None))
    assert live.opened == ["m-a", "m-b", "m-c"] and live_dial._live_refusal(last) == ""
    assert live_dial._live_refusal(_ApiError(1011, "Internal error, code 14030")) == ""


def test_listing_models_does_not_block_the_audio_loop():
    seen = {}

    def listing():
        seen["thread"] = threading.current_thread()
        return []

    live = _Live(fail=_ApiError(1007, "no"))
    models = type("_M", (), {"list": staticmethod(listing)})()
    asyncio.run(live_dial._open_live_session(_Client(live, models), None))
    assert seen["thread"] is not threading.main_thread(), "models.list() ran on the event loop"


def test_a_resumed_session_dials_only_the_model_that_made_its_handle():
    """23 Dec 2026: a handle refused by its own model was walked through every other one, and
    the models list's last answer (a quota) ended the call."""
    def _listed():
        raise AssertionError("a resume asked the API for other models")
    live = _Live(fail=_ApiError(1008, "session is already connected to an existing client"))
    client = _Client(live, models=type("_M", (), {"list": staticmethod(_listed)})())
    cm, session, name, err = asyncio.run(live_dial._open_live_session(client, None, only="m-b"))
    assert name == "" and live.opened == ["m-b"], live.opened
    assert "already connected" in str(err)


def test_a_resumed_session_opens_on_its_model():
    live = _Live()
    cm, session, name, err = asyncio.run(live_dial._open_live_session(_Client(live), None, only="m-c"))
    assert name == "m-c" and live.opened == ["m-c"] and err is None

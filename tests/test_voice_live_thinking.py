"""Every dial of the primary Live model was refused: «1007 Thinking budget is not
supported for this model».

The call sent `ThinkingConfig(thinking_budget=0)` to every candidate. The 2.5
native-audio line takes a budget; the 3.x line (`gemini-3.8-live`) refuses one and
takes a `thinking_level` instead. So each candidate gets the thinking setting its
own line accepts, and a model that still refuses thinking is dialled again
without any, never skipped for it.
"""
from __future__ import annotations

import asyncio
import contextlib

import pytest
from google.genai import types


class _Session:
    def __init__(self, refusal: str) -> None:
        self.refusal = refusal

    async def send_realtime_input(self, **kwargs):
        if self.refusal:
            raise RuntimeError(self.refusal)


class _Live:
    """Refuses a dial the way the real API does, from the config it was given."""

    def __init__(self, refuse_budget=(), refuse_any=()) -> None:
        self.refuse_budget, self.refuse_any = set(refuse_budget), set(refuse_any)
        self.dials: list = []

    def connect(self, *, model: str, config=None):
        thinking = config.thinking_config if config is not None else None
        self.dials.append((model, thinking))
        refusal = ""
        if (thinking is not None and thinking.thinking_budget is not None
                and model in self.refuse_budget | self.refuse_any):
            refusal = "1007 None. Thinking budget is not supported for this model."
        elif thinking is not None and model in self.refuse_any:
            refusal = "1007 None. Thinking level is not supported for this model."

        @contextlib.asynccontextmanager
        async def _cm():
            yield _Session(refusal)

        return _cm()


class _Client:
    def __init__(self, live) -> None:
        self.aio = type("_Aio", (), {"live": live})()


@pytest.fixture()
def loop():
    lp = asyncio.new_event_loop()
    try:
        yield lp
    finally:
        lp.run_until_complete(lp.shutdown_asyncgens())
        lp.close()


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    import mongomock

    import app.api.voice_ws._config as cfg
    import app.db as appdb
    import app.utils.thread_pool as tp

    monkeypatch.setattr(tp, "submit_background", lambda fn, *a, _label=None, **k: fn(*a, **k))
    appdb.configure(mongomock.MongoClient()["t"])
    cfg._reset_live_model_cache()
    yield
    cfg._reset_live_model_cache()
    appdb.reset()


def _config():
    return types.LiveConnectConfig(response_modalities=["AUDIO"])


def _dial(monkeypatch, loop, live, names, cfg=None):
    import app.api.voice_ws.session as session_mod

    monkeypatch.setattr(session_mod, "live_model_candidates", lambda: tuple(names))
    monkeypatch.setattr(session_mod, "pinned_live_model", lambda: names[0])
    return loop.run_until_complete(
        session_mod._open_live_session(_Client(live), cfg or _config()))


def test_the_3x_line_gets_a_thinking_level_never_a_budget():
    from app.api.voice_ws.session import _thinking_for

    for name in ("gemini-3.8-live", "gemini-3.1-flash-live-preview"):
        t = _thinking_for(name)
        assert t is not None and t.thinking_budget is None, name
        assert t.thinking_level == types.ThinkingLevel.MINIMAL
        assert t.include_thoughts is False


def test_the_2_5_line_keeps_its_zero_budget():
    from app.api.voice_ws.session import _thinking_for

    t = _thinking_for("gemini-2.5-flash-native-audio-latest")
    assert t.thinking_budget == 0 and t.thinking_level is None
    assert t.include_thoughts is False


def test_a_model_of_no_known_line_is_sent_no_thinking_setting():
    from app.api.voice_ws.session import _thinking_for

    assert _thinking_for("some-live-model-google-adds") is None


def test_the_primary_model_opens_with_no_budget_sent(monkeypatch, loop):
    live = _Live(refuse_budget={"gemini-3.8-live"})
    _cm, _s, name, err = _dial(monkeypatch, loop, live,
                               ["gemini-3.8-live", "gemini-2.5-flash-native-audio-latest"])
    assert name == "gemini-3.8-live", err
    assert [m for m, _ in live.dials] == ["gemini-3.8-live"], "it walked past the primary"


def test_a_model_that_refuses_any_thinking_is_dialled_again_without_it(monkeypatch, loop):
    import app.api.voice_ws.session as session_mod

    live = _Live(refuse_any={"gemini-3.8-live"})
    _cm, _s, name, err = _dial(monkeypatch, loop, live,
                               ["gemini-3.8-live", "gemini-2.5-flash-native-audio-latest"])
    assert name == "gemini-3.8-live", err
    assert live.dials[0][1] is not None
    assert live.dials[1] == ("gemini-3.8-live", None)
    # Remembered: the next call does not pay the refused dial again.
    assert session_mod._thinking_for("gemini-3.8-live") is None


def test_a_refusal_outlives_the_process(monkeypatch, loop):
    """24 Dec 2026: the first call after each restart dialled with a thinking level the model
    refuses (1007) and then again. The refusal is kept with the pinned model, so a new
    process dials once."""
    import app.api.voice_ws._config as cfg

    names = ["gemini-3.8-live"]
    _dial(monkeypatch, loop, _Live(refuse_any=set(names)), names)
    from app.db import get_db

    row = get_db()[cfg._LIVE_MODEL_COLL].find_one({"_id": cfg._LIVE_MODEL_ID}) or {}
    assert (row.get("refused") or {}).get("thinking") == names, row
    cfg._reset_live_model_cache()          # the dyno restarted; the database is the same

    live = _Live(refuse_any=set(names))
    _cm, _s, name, err = _dial(monkeypatch, loop, live, names)
    assert name == "gemini-3.8-live", err
    assert live.dials == [("gemini-3.8-live", None)], "the refused dial was paid again"


def test_a_refusal_about_something_else_still_walks_on(monkeypatch, loop):
    class _Refuses(_Live):
        def connect(self, *, model, config=None):
            self.dials.append((model, None))

            @contextlib.asynccontextmanager
            async def _cm():
                yield _Session("1007 CONTENT_TYPE_AUDIO is not supported"
                               if model == "gemini-3.8-live" else "")

            return _cm()

    live = _Refuses()
    _cm, _s, name, _err = _dial(monkeypatch, loop, live,
                                ["gemini-3.8-live", "gemini-2.5-flash-native-audio-latest"])
    assert name == "gemini-2.5-flash-native-audio-latest"
    assert [m for m, _ in live.dials].count("gemini-3.8-live") == 1


def test_the_settings_handed_in_are_not_changed_for_the_next_candidate(monkeypatch, loop):
    cfg = _config()
    _dial(monkeypatch, loop, _Live(refuse_any={"gemini-3.8-live"}), ["gemini-3.8-live"], cfg)
    assert cfg.thinking_config is None

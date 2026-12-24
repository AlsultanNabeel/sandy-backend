"""One time limit for a whole chain of providers, not one each (B1-10, B5-08, B3-10), a stream
that stalls opens the circuit (B1-11), and one bad request is not remembered against a model (B5-19)."""
from __future__ import annotations

import time
from types import SimpleNamespace as NS

import pytest

from app.brain import loop, model
from app.integrations import openai_client as oc
from app.utils.circuit_breaker import CircuitBreaker, CircuitOpenError


@pytest.fixture
def hung(monkeypatch):
    """Every provider hangs until its own timeout (told in hundredths); the waits asked for."""
    waits = []

    def hang(name):
        def ask(*_a, timeout=None, **_k):
            waits.append((name, round(timeout or oc.DEFAULT_CHAT_TIMEOUT_S, 1)))
            time.sleep(waits[-1][1] / 100)
            raise TimeoutError(name)
        return ask
    monkeypatch.setattr(model, "chat_fn", lambda: hang("primary"))
    monkeypatch.setattr(oc, "chat_fn", lambda: hang("primary"))
    monkeypatch.setattr(model, "fallback_fn", lambda: hang("fallback"))
    monkeypatch.setattr(model, "openai_direct_client", lambda: None)
    monkeypatch.setattr(oc, "azure_is_primary", lambda: True)
    return waits


def test_a_bounded_call_leaves_the_fallback_its_time(hung, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(model.time, "monotonic", lambda: clock[0])

    def primary(*_a, timeout, **_k):
        hung.append(("primary", timeout))
        clock[0] += timeout
        raise TimeoutError()
    monkeypatch.setattr(oc, "chat_fn", lambda: primary)
    monkeypatch.setattr(model, "fallback_fn", lambda: lambda **kw: hung.append(("fallback", kw["timeout"])) or "ok")
    assert model.answer([], max_tokens=5, temperature=0, budget=25) == "ok"
    assert hung == [("primary", 15.0), ("fallback", 10.0)]


def test_a_turns_steps_share_one_time(hung, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(model.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(time, "sleep", lambda s: clock.__setitem__(0, clock[0] + s * 100))
    with model.turn_budget(40):
        for _ in range(5):
            assert model.complete([], []) is None
        assert clock[0] <= 40
    assert [w for _n, w in hung] == [15, 15, 10]
    model.complete([], [])                       # outside a turn each waits its own again
    assert hung[-1] == ("fallback", 15)


def test_the_turn_is_shorter_than_the_ledgers_own_limit():
    from app.api import conversations_api
    assert loop.TURN_S <= conversations_api._TURN_STALE_S / 2


def test_the_image_route_answers_in_time_and_gives_the_unit_back(monkeypatch):
    from app.brain import background
    from app.features import vision
    seen = []
    monkeypatch.setattr(background, "call", lambda *a, **kw: seen.append(kw["budget"]) or NS(
        choices=[NS(message=NS(content="a cat"))]))
    monkeypatch.setattr(vision, "_build_sandy_vision_system", lambda uid=None: "")
    assert vision.analyze_image_with_azure(b"x", "?", budget_s=25) == "a cat" and seen == [25]


def _stall():
    yield "a word"
    raise TimeoutError("silence")


def test_a_stream_that_stalls_opens_the_circuit():
    cb = CircuitBreaker("t", failure_threshold=2)
    for _ in range(2):
        with pytest.raises(TimeoutError):
            list(cb.watched(cb.open(_stall)))
    with pytest.raises(CircuitOpenError):
        cb.open(_stall)


def test_his_stop_is_no_failure_and_a_whole_stream_is_a_success():
    cb = CircuitBreaker("t", failure_threshold=1)
    for _ in range(3):
        stream = cb.watched(cb.open(_stall))
        assert next(stream) == "a word"
        stream.close()
    assert cb.state == "CLOSED" and list(cb.watched(cb.open(lambda: iter("ab")))) == ["a", "b"]


def test_a_probe_nobody_read_does_not_shut_the_circuit_for_good(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr("app.utils.circuit_breaker.time.monotonic", lambda: clock[0])
    cb = CircuitBreaker("t", failure_threshold=1, recovery_timeout=10)
    with pytest.raises(TimeoutError):
        list(cb.watched(cb.open(_stall)))
    clock[0] += 11
    cb.open(lambda: iter("ab"))                  # the probe, never read
    with pytest.raises(CircuitOpenError):
        cb.call(lambda: 1)
    clock[0] += 61
    assert cb.call(lambda: 1) == 1 and cb.state == "CLOSED"


def test_one_bad_schema_does_not_turn_json_off_for_the_model():
    class Bad(Exception):
        param = "response_format"
    sent = []

    def create(**kw):
        sent.append(sorted(kw))
        if kw.get("response_format") == "bad":
            raise Bad()
        return "ok"
    client = NS(chat=NS(completions=NS(create=create)))
    oc._ADAPTED.pop("m-json", None)
    base = {"model": "m-json", "messages": []}
    assert oc._create_chat_adapting(client, {**base, "response_format": "bad"}) == "ok"
    assert oc._create_chat_adapting(client, {**base, "response_format": "good"}) == "ok"
    assert "response_format" in sent[-1]


def test_a_light_steps_tokens_are_counted_when_it_stops_at_a_tool(monkeypatch):
    from app.features import trace_store
    from app.utils import thread_pool
    noted, later = [], []
    monkeypatch.setattr(trace_store, "note_usage", lambda p, m, usage, ms=0: noted.append(usage))
    monkeypatch.setattr(thread_pool, "submit_background", lambda fn, **k: later.append(fn))
    tool = NS(usage=None, choices=[NS(finish_reason=None, delta=NS(content=None, tool_calls=[
        NS(id="1", index=0, function=NS(name="x", arguments=""))]))])
    chunks = [tool, tool, NS(usage="tokens", choices=[])]

    class Answer:
        closed = False

        def __init__(self):
            self.left = iter(chunks)

        def __iter__(self):
            return self.left

        def close(self):
            self.closed = True
    answer = Answer()
    stream = oc._CountingStream(answer, CircuitBreaker("t"), "azure", "m", 0.0)
    assert model._from_stream(stream, lambda _t: None, until_tool=True).tool_calls
    assert noted == [] and not answer.closed     # his answer did not wait for it
    later[0]()
    assert noted == ["tokens"] and answer.closed


@pytest.mark.parametrize("language", ["ar", "en"])
def test_a_search_that_failed_is_not_traced_as_done(monkeypatch, language):
    from app.brain import lang, tools_world
    from app.features import research
    from app.integrations import exa_client
    waits = []

    def down(_q, _k, _n, timeout):
        waits.append(timeout)
        raise OSError("down")
    monkeypatch.setattr(exa_client, "_do_search", down)
    monkeypatch.setattr(exa_client, "_cb", CircuitBreaker("t"))
    monkeypatch.setattr(research, "EXA_API_KEY", "k")
    with lang.using(language):
        out = tools_world.web_search({"query": "x"}, NS(message="x"))
        assert out == {"ok": False, "reply": lang.say("research_error", query="x")}
    assert waits == [15]

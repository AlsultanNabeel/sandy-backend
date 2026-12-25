"""A web search that could not run is an error, never «nothing found»: a task that watches a
search keeps what it had and reports nothing new."""
from __future__ import annotations

import pytest
import requests

from app.brain import lang, task_runner
from app.brain.ctx import TurnCtx
from app.features import research
from app.integrations import exa_client
from app.utils.circuit_breaker import CircuitBreaker


@pytest.fixture
def down(monkeypatch):
    asked = []

    def fail(*args):
        asked.append(args)
        raise ConnectionError("provider down")
    monkeypatch.setattr(exa_client, "_do_search", fail)
    monkeypatch.setattr(exa_client, "_cb", CircuitBreaker(name="exa-test", failure_threshold=2, recovery_timeout=60.0))
    monkeypatch.setattr(research, "EXA_API_KEY", "test")
    return asked


def test_a_tasks_check_fails_and_so_does_it_with_the_circuit_open(down):
    spec = {"probe": {"tool": "web_search", "args": {"query": "أسعار"}}}
    for _ in range(4):
        with pytest.raises(Exception):  # noqa: B017 — whatever it is, the task counts it failed
            task_runner._probe(spec, TurnCtx(user_id="userA"))
    # Any error passed the block above, a broken call too; the provider's count says it was the
    # provider that failed, twice, and the circuit that held the last two back.
    assert len(down) == 2


@pytest.mark.parametrize("language", ["ar", "en"])
def test_he_is_told_the_service_failed_not_that_nothing_was_found(down, language):
    with lang.using(language):
        for _ in range(3):
            assert research.web_answer("x", "x") == (False, lang.say("research_error", query="x"))
    assert len(down) == 2                    # the provider failed, not a call that never reached it


@pytest.mark.parametrize("language, word", [("ar", "رصيد"), ("en", "credit")])
def test_no_credit_is_said_as_no_credit_and_never_as_a_bad_connection(monkeypatch, language, word):
    """24 Dec 2026: the search service answered 402 and he was told the connection had failed."""
    def no_credit(*_args):
        answer = requests.Response()
        answer.status_code = 402
        answer.raise_for_status()
    monkeypatch.setattr(exa_client, "_do_search", no_credit)
    monkeypatch.setattr(exa_client, "_cb", CircuitBreaker(name="exa-test", failure_threshold=2, recovery_timeout=60.0))
    monkeypatch.setattr(research, "EXA_API_KEY", "test")
    with lang.using(language):
        for _ in range(3):                   # the service answered: its circuit stays closed
            ran, said = research.web_answer("x", "x")
            assert not ran and said == lang.say("research_no_credit")
            assert word in said and said != lang.say("research_error", query="x")


def test_nothing_found_is_still_nothing_found(monkeypatch):
    monkeypatch.setattr(exa_client, "_do_search", lambda *a: [])
    monkeypatch.setattr(research, "EXA_API_KEY", "test")
    assert research.web_results("x") == []
    with lang.using("en"):
        assert research.web_answer("x", "x") == (True, lang.say("research_none", query="x"))

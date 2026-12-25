import faulthandler
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "cloud"))

# How long the process may take to end after its last test.
_END_S = 120


@pytest.hookimpl(trylast=True)
def pytest_unconfigure(config):
    """Python waits at its end for every pool's threads: one left waiting by a test held the run
    for ever, after a full pass. `faulthandler_timeout` (pytest.ini) covers the tests only."""
    if not hasattr(config, "workerinput"):
        faulthandler.dump_traceback_later(_END_S, exit=True, file=os.dup(2))


@pytest.fixture(autouse=True)
def _fresh_circuit_breakers(monkeypatch):
    """Every test starts with the model breaker closed.

    It is a module-level singleton, so five failures in one test (a stubbed
    client that raises, a missing key) left the breaker OPEN for every test
    after it — and a later test that drove a real code path through it failed
    or passed depending on the order the suite happened to run in.
    """
    from app.integrations import openai_client
    from app.utils.circuit_breaker import CircuitBreaker

    old = openai_client._cb
    monkeypatch.setattr(openai_client, "_cb", CircuitBreaker(
        name=old.name, failure_threshold=old.failure_threshold,
        recovery_timeout=old.recovery_timeout))
    yield


@pytest.fixture(autouse=True)
def _no_real_fallback_model(monkeypatch):
    """A stubbed primary that fails falls back to the larger deployment and OpenAI direct; with
    the keys a local `.env` loads, that would be a real, paid call. Neither is configured
    unless a test sets it (and stubs it) itself."""
    from app import config
    from app.integrations import openai_client

    monkeypatch.setattr(config, "OPENAI_API_KEY", "")
    monkeypatch.setattr(config, "AZURE_OPENAI_CHAT_FALLBACK_DEPLOYMENT", "")
    monkeypatch.setattr(openai_client, "_direct_client", None)
    monkeypatch.setattr(openai_client, "_fallback_fn", None)
    yield


@pytest.fixture(autouse=True)
def _fresh_account_generations(monkeypatch):
    """Every test reads accounts from its own database.

    `auth_handlers` keeps each account's token generation for a minute; kept across
    tests, an account one test made answered for another test's empty database.
    """
    from app.api import auth_handlers

    monkeypatch.setattr(auth_handlers, "_generations", {})
    yield


@pytest.fixture(autouse=True)
def _a_token_has_an_account(monkeypatch):
    """A token is only ever issued to an account that exists, and the server now refuses
    one whose account is gone. Tests mint tokens directly, so minting one makes sure its
    account row is there (never touching one that is, so a test's generation stays). A row
    made here has agreed to the AI services, as every account the app reaches past its
    consent screen has; a test about the consent makes its account first
    (`tests/test_ai_consent.py`)."""
    from app import db as appdb
    from app.api import auth_handlers
    from app.features import users_store

    real = auth_handlers.make_token
    agreed = {"version": users_store.AI_CONSENT_VERSION}

    def make_token(role, user_id=None, gen=0):
        db = appdb.get_db()
        if user_id and db is not None:
            db["sandy_users"].update_one({"_id": user_id}, {"$setOnInsert": {
                "_id": user_id, users_store.AI_CONSENT_FIELD: agreed}},
                                         upsert=True)
        return real(role, user_id=user_id, gen=gen)

    monkeypatch.setattr(auth_handlers, "make_token", make_token)
    yield


@pytest.fixture(autouse=True)
def _a_currency_is_chosen(request, monkeypatch):
    """No expense is saved before he chose a currency (`features/money`): a test is about someone
    who chose the shekel, unless it asks for `no_currency`. Rates come from no real service."""
    from app.features import rates, users_store

    monkeypatch.setattr(rates.http_read, "call", _no_rates(rates.http_read.call))
    monkeypatch.setattr(rates, "_known", {})
    if "no_currency" not in request.fixturenames:
        real = users_store.get_currency
        monkeypatch.setattr(users_store, "get_currency", lambda user_id: real(user_id) or "ILS")


@pytest.fixture
def no_currency():
    """He has not chosen a currency yet."""


def _no_rates(real):
    def call(method, url, **kw):
        if "frankfurter" in url:
            import requests
            raise requests.ConnectionError("no network in tests")
        return real(method, url, **kw)
    return call


@pytest.fixture(autouse=True)
def _sign_up_open(monkeypatch):
    """Tests open accounts freely; who may is tested on its own (`test_sign_in_under_pressure`)."""
    from app import config
    monkeypatch.setattr(config, "SANDY_SIGNUP", "open", raising=False)


@pytest.fixture(autouse=True)
def _fresh_calls(monkeypatch):
    """Every test starts with no call open in this process.

    `calls` keeps the process's open calls in memory. A test that claimed one and never
    released it left it there, and a later test that erased the same account waited for a
    call that would never close; in a run in order that test came first and passed, in
    parallel it could come after and fail.
    """
    from app.api.voice_ws import calls

    monkeypatch.setattr(calls, "_here", {})
    monkeypatch.setattr(calls, "_to_end", set())
    yield

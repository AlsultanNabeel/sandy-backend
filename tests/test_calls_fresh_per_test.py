"""The process's open calls are each test's own (`conftest._fresh_calls`).

The first test leaves a call open on purpose, as several voice tests do; the second, in the
same process right after it, must not see it. Before the fixture, an erase of the account
in the second waited for that call to close and gave up."""
from __future__ import annotations

from app.api.voice_ws import calls


def test_a_call_left_open_by_one_test():
    assert calls.claim("u1", "8421")


def test_is_not_open_in_the_next():
    assert calls.end_for("u1"), "a call another test left open was waited for"

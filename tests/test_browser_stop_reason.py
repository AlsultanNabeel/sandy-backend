"""Whatever stopped a browser job is told with its exact reason, never only «it stopped» or
«something went wrong» (15 Dec 2026: he asked why a fill stopped and could not be told)."""
from __future__ import annotations

import asyncio

import pytest
from pymongo.errors import AutoReconnect
from test_browser_fill import _fill, _job, _last_job, _level, world  # noqa: F401
from brain_fakes import brain_db  # noqa: F401

from app import config
from app.brain import lang
from app.brain.browser_gate import GateError
from app.features import browser_job, browser_store
from app.features import browser_told
from app.integrations.steel_client import SteelError

SITE = "booking.com"
CAP = f"${config.SANDY_BROWSER_FILL_USD:.2f}"


def _told(reason, mode=browser_store.FILL, language="en", **more):
    row = {"status": browser_store.FAILED, "reason": reason, "site": SITE, "mode": mode, **more}
    with lang.using(language):
        return browser_told.told(row)


@pytest.mark.parametrize("mode", [browser_store.FILL, browser_store.BROWSE])
@pytest.mark.parametrize("reason, words", [
    ("cost", CAP), ("steps", "25 steps"), ("slow", "6 minutes"), ("step_slow", "30 seconds"),
    ("loop", "same button")])
def test_a_limit_is_told_by_name_and_amount(mode, reason, words):
    said = _told(reason, mode, limit_s=browser_job.AGENT_RUN_S)
    assert words in said, said


@pytest.mark.parametrize("mode", [browser_store.FILL, browser_store.BROWSE])
def test_a_fault_is_told_with_its_error(mode):
    said = _told("broke", mode, error="SteelError: session closed")
    assert "SteelError: session closed" in said and "something went wrong" not in said


@pytest.mark.parametrize("mode", [browser_store.FILL, browser_store.BROWSE])
def test_an_end_with_no_error_still_names_its_reason(mode):
    said = _told("broke", mode)
    assert "«broke»" in said and "something went wrong" not in said


def test_a_fill_that_never_pressed_send_says_so():
    said = _told("unfinished")
    assert "without pressing the final send button" in said and "reminded it 3 times" in said
    assert "ضغط" in _told("unfinished", language="ar") or "زر الإرسال" in _told("unfinished", language="ar")


def test_an_untested_library_is_told_as_that():
    with lang.using("en"):
        said = lang.say("browser_unproven", site=SITE)
    assert "isn't the version we tested" in said


def test_a_fault_keeps_its_kind_and_message_but_no_address():
    error = browser_job._fault(SteelError("Steel answered 502 for https://api.steel.dev/v1/sessions?key=abc"))
    assert error == "SteelError: Steel answered 502 for api.steel.dev"
    assert browser_job._fault(ValueError()) == "ValueError"
    assert len(browser_job._fault(RuntimeError("x" * 500))) == 120


@pytest.mark.parametrize("exc, kind", [(SteelError("session gone"), "SteelError: session gone"),
                                       (GateError("interception lost"), "GateError: interception lost")])
def test_a_fill_that_breaks_tells_him_the_error(world, monkeypatch, exc, kind):  # noqa: F811
    _level("submit")

    async def agent(row, gate, client, tab, user_id, asked):
        raise exc
    monkeypatch.setattr(browser_job, "AGENT", agent)
    out = _fill("en")
    assert out["ok"] is False and kind in out["reply"]
    assert _job(_last_job())["error"] == kind


def test_a_browser_call_past_its_time_is_told_as_that(world, monkeypatch):  # noqa: F811
    _level("submit")

    async def agent(row, gate, client, tab, user_id, asked):
        raise asyncio.TimeoutError
    monkeypatch.setattr(browser_job, "AGENT", agent)
    out = _fill("en")
    assert out["ok"] is False and "the page took too long to answer" in out["reply"]


@pytest.mark.parametrize("error", [TypeError("odd"), AttributeError("odd"), AutoReconnect("odd")])
def test_whatever_breaks_a_fill_it_ends_told_and_its_place_is_free(world, monkeypatch, error):  # noqa: F811
    _level("submit")

    def breaks(*_a):
        async def run():
            raise error
        return run()
    monkeypatch.setattr(browser_job, "AGENT", breaks)
    for _ in range(browser_job.config.SANDY_BROWSER_FILLS + 1):       # each gave its place back
        assert _fill("en")["ok"] is False
    rows = list(browser_job.get_db()[browser_store.COLLECTION].find())
    assert len(rows) == browser_job.config.SANDY_BROWSER_FILLS + 1
    assert all((r["status"], r["reason"]) == ("failed", "broke") and r["closed_at"] for r in rows), rows

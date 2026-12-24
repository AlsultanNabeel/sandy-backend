"""Steel closes a session at 15 minutes on our plan, and a fill's parts can add up past it (six
minutes of work, five waiting for his yes, five handed to him): every wait is cut to what the
session has left, so the fill ends itself and says so, never a dead page under it."""
from __future__ import annotations

from datetime import timedelta

from app.brain import lang
from app.features import browser_ask, browser_job, browser_sessions, browser_store
from app.features import browser_told
from app.integrations import steel_client

FULL = steel_client.SESSION_MS / 1000 - browser_sessions.SESSION_MARGIN_S


def _row(minutes_ago):
    return {"created_at": browser_store._now() - timedelta(minutes=minutes_ago)}


def test_a_fresh_fill_has_the_whole_session():
    assert abs(browser_sessions._session_left(_row(0)) - FULL) < 2


def test_a_late_question_waits_only_what_the_session_has_left():
    assert browser_ask._hold_s(_row(0)) == browser_ask.HOLD_S
    left = browser_ask._hold_s(_row(11))
    assert 0 < left < browser_ask.HOLD_S and abs(left - (FULL - 11 * 60)) < 2
    assert browser_ask._hold_s(_row(20)) == 0


def test_the_parts_of_a_fill_could_pass_the_session_without_the_cut():
    assert browser_job.AGENT_RUN_S + browser_ask.HOLD_S + browser_job.HANDED_S > FULL


def test_a_shorter_wait_is_told_as_it_was():
    row = {"status": browser_store.STOPPED, "reason": "expired", "site": "s.example", "waited_s": 120}
    for language, words in ((lang.AR, "٢"), (lang.EN, "2 minutes")):
        with lang.using(language):
            line = browser_told.told(row)
            assert words in line or "2" in line
    with lang.using(lang.EN):
        assert "5 minutes" in browser_told.told({**row, "waited_s": None})

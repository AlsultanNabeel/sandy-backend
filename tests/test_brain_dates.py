"""Dates in his words: a month's name, a day and a month in numbers, a day of the month. The
number of a date is never read as an hour."""
from __future__ import annotations

from datetime import date, datetime

import pytest

from app.brain import when as W
from app.utils.time import USER_TZ

NOW = datetime(2026, 12, 23, 15, 10, tzinfo=USER_TZ)


class _Now(datetime):
    @classmethod
    def now(cls, tz=None):
        return NOW.astimezone(tz) if tz else NOW.replace(tzinfo=None)


@pytest.fixture(autouse=True)
def _that_afternoon(monkeypatch):
    """Wednesday 23 Dec 2026, 15:10, and no model to ask: the code alone reads these."""
    monkeypatch.setattr(W, "datetime", _Now)
    monkeypatch.setattr("app.utils.time_awareness.datetime", _Now)
    monkeypatch.setattr("app.utils.arabic_days.datetime", _Now)
    monkeypatch.setattr(W, "_parse_with_model", lambda text: None)


def _when(text):
    at = W.parse_when(text)
    return W.local_text(at) if at else None


@pytest.mark.parametrize("text, want", [
    ("5 يناير", "2027-01-05 09:00"),
    ("٥ يناير الساعة ٣", "2027-01-05 15:00"),
    ("5 January at 9", "2027-01-05 09:00"),
    ("January 5 at 3pm", "2027-01-05 15:00"),
    ("Jan 5 9am", "2027-01-05 09:00"),
    ("March 3", "2027-03-03 09:00"),
    ("March 3rd, 2027 at 6:30 pm", "2027-03-03 18:30"),
    ("the 5th of January at 5", "2027-01-05 17:00"),
    ("at 3pm on January 5", "2027-01-05 15:00"),
    ("12/5 الساعة 3", "2027-05-12 15:00"),              # the day first
    ("15/1/2027", "2027-01-15 09:00"),
    ("15/1/2027 at 5pm", "2027-01-15 17:00"),
    ("15-1-2027 الساعة 8 الصبح", "2027-01-15 08:00"),
    ("on the 5th at 3pm", "2027-01-05 15:00"),
    ("3 شباط", "2027-02-03 09:00"),
    ("20 كانون الثاني الساعة 4", "2027-01-20 16:00"),
    ("7 آب الساعة 10 الصبح", "2027-08-07 10:00"),
    ("1 أيار", "2027-05-01 09:00"),
    ("24 ديسمبر", "2026-12-24 09:00"),
    ("23 December at 8pm", "2026-12-23 20:00"),          # today, still ahead
    ("23/12 الساعة 2 الظهر", "2027-12-23 14:00"),        # today's has gone: next year's
])
def test_a_date_is_never_an_hour(text, want):
    assert _when(text) == want


@pytest.mark.parametrize("text", [
    "31 February at 3", "31/2 الساعة 5", "15/13 at 3", "29/2/2027 at 9",      # no such day
    "1 كانون الساعة 3",                                      # which of the two is not said
    "15/1/2025 at 5", "March 3 2030",                          # over, or years away
])
def test_a_date_that_cannot_be_is_refused(text):
    assert _when(text) is None


@pytest.mark.parametrize("text, want", [
    ("may I at 5", "2026-12-23 17:00"),                      # a word, not the month
    ("الساعة 5", "2026-12-23 17:00"),
    ("5:30", "2026-12-23 17:30"),
    ("يوم 15 الساعة 5", "2027-01-15 17:00"),
])
def test_an_hour_is_still_an_hour(text, want):
    assert _when(text) == want


@pytest.mark.parametrize("text, want", [
    ("15/12", date(2026, 12, 15)), ("December 1", date(2026, 12, 1)), ("١ كانون الأول", date(2026, 12, 1)),
    ("5 يناير", date(2027, 1, 5)), ("20 أكتوبر", date(2026, 10, 20)), ("the 20th", date(2026, 12, 20)),
    ("15/12/2025", date(2025, 12, 15)), ("29/2/2024", date(2024, 2, 29)),
    ("1 كانون", None), ("31/2", None),
])
def test_a_table_takes_the_nearest_such_day_past_ones_too(text, want):
    assert W.parse_day(text, NOW) == want

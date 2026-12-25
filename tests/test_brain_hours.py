"""The hour in his words: after midnight, midnight itself, a half and a quarter, a day that is over,
and a date with no hour."""
from __future__ import annotations

from datetime import date

import pytest
from test_brain_dates import NOW, _that_afternoon, _when  # noqa: F401 (Wed 23 Dec 2026, 15:10)

from app.brain import when as W


@pytest.mark.parametrize("text, want", [
    ("الساعة 1 بالليل", "2026-12-24 01:00"), ("صحيني الساعة ٢ بالليل", "2026-12-24 02:00"),
    ("tonight at 1", "2026-12-24 01:00"), ("4 at night", "2026-12-24 04:00"),
    ("الليلة الساعة 1", "2026-12-24 01:00"),
    ("الساعة 9 بالليل", "2026-12-23 21:00"), ("tonight at 8", "2026-12-23 20:00"),
    ("الليلة الساعة 8", "2026-12-23 20:00"), ("الساعة 1 الظهر", "2026-12-24 13:00"),
    ("بكرا الساعة 1 الظهر", "2026-12-24 13:00"),
    # «الضهر» as he says it, and a noon hour gone by today is tomorrow's noon, not tonight.
    ("الساعة 2 الضهر", "2026-12-24 14:00"), ("الساعة 1 الضهر", "2026-12-24 13:00"),
    ("بكرا الساعة 11 الضهر", "2026-12-24 11:00"), ("الساعة 3 المساء", "2026-12-24 15:00"),
])
def test_after_midnight_and_the_evening(text, want):
    assert _when(text) == want


@pytest.mark.parametrize("text, want", [
    ("12am", "2026-12-24 00:00"), ("at 12:30 am", "2026-12-24 00:30"), ("tomorrow at 12:30 a.m.", "2026-12-24 00:30"),
    ("الساعة 12 الصبح", "2026-12-24 00:00"), ("12 بالليل", "2026-12-24 00:00"),
    ("12pm tomorrow", "2026-12-24 12:00"), ("بكرا الساعة 12 الظهر", "2026-12-24 12:00"),
])
def test_twelve_is_midnight_or_noon(text, want):
    assert _when(text) == want


@pytest.mark.parametrize("text, want", [
    ("half past 5", "2026-12-23 17:30"), ("quarter to 6", "2026-12-23 17:45"), ("quarter past 6", "2026-12-23 18:15"),
    ("الساعة 5 و ربع", "2026-12-23 17:15"), ("الساعة 5 ونص", "2026-12-23 17:30"), ("الساعة 6 إلا ربع", "2026-12-23 17:45"),
    ("الساعة 5 وتلت", "2026-12-23 17:20"),
    ("بعد بكرا", "2026-12-25 09:00"), ("بعد بكرا الساعة 5", "2026-12-25 17:00"), ("day after tomorrow at 9am", "2026-12-25 09:00"),
])
def test_parts_of_the_hour_and_the_day_after_tomorrow(text, want):
    assert _when(text) == want


@pytest.mark.parametrize("text", ["yesterday at 5", "امبارح الساعة 5", "last friday at 3", "الجمعة الماضية الساعة 3",
                                  "today at 3pm", "اليوم الساعة 9 الصبح"])
def test_a_time_that_is_over_is_never_moved_to_another_day(text):
    assert _when(text) is None


@pytest.mark.parametrize("text, want", [
    ("بعد بكرا", date(2026, 12, 25)), ("day after tomorrow", date(2026, 12, 25)),
    ("last friday", date(2026, 12, 18)), ("الجمعة الماضية", date(2026, 12, 18)), ("الجمعة اللي فاتت", date(2026, 12, 18)),
    ("last wednesday", date(2026, 12, 16)), ("الجمعة", date(2026, 12, 25)),
    ("yesterday at 5", date(2026, 12, 22)), ("امبارح الساعة 5", date(2026, 12, 22)), ("أول امبارح", date(2026, 12, 21)),
    ("بكرا", date(2026, 12, 24)),
])
def test_a_table_takes_the_day_he_named(text, want):
    assert W.parse_day(text, NOW) == want


def test_midnight_he_asked_for_is_midnight_and_a_bare_date_is_nine():
    assert _when("2026-12-24 00:00") == "2026-12-24 00:00"
    assert _when("2026-12-24T00:00:00") == "2026-12-24 00:00"
    assert _when("2026-12-24") == "2026-12-24 09:00"


def test_a_reminder_for_today_with_no_hour_is_asked_about_and_a_due_of_today_stands():
    assert _when("2026-12-23") is None
    assert W.local_text(W.parse_when("2026-12-23", due=True)) == "2026-12-23 09:00"
    assert W.local_text(W.parse_when("2026-12-24T00:00:00", due=True)) == "2026-12-24 09:00"

"""Times and repeats as he says them: the hour in words, a day of the month with no hour, a
weekday that is coming, a wake-up, and several days in one repeat."""
from __future__ import annotations

from datetime import datetime, timezone

import pytest
from test_brain_dates import NOW, _that_afternoon, _when  # noqa: F401 (Wed 23 Dec 2026, 15:10)

from app.blocks import schedules
from app.brain import repeats
from app.brain import when as W
from app.services.schedule_runner import next_occurrence
from app.utils.time import USER_TZ


@pytest.mark.parametrize("text, want", [
    ("عالخمسة", "2026-12-23 17:00"), ("عالخمسه", "2026-12-23 17:00"), ("ع الخمسة", "2026-12-23 17:00"),
    ("على السته", "2026-12-23 18:00"), ("عالسته المسا", "2026-12-23 18:00"), ("عالست", "2026-12-23 18:00"),
    ("بكرا عالسبعة", "2026-12-24 07:00"), ("بكره عالتمنيه الصبح", "2026-12-24 08:00"),
    ("الساعة خمسة ونص", "2026-12-23 17:30"), ("الساعه تلاته وربع", "2026-12-23 15:15"),
    ("العشرة الصبح", "2026-12-24 10:00"), ("بكرا الساعة تسعة", "2026-12-24 09:00"),
    ("العشره بدل التسعه", "2026-12-23 22:00"), ("عالسبعة مش عالستة", "2026-12-23 19:00"),
    ("عشرة وعشرة الصبح", "2026-12-24 10:10"), ("الساعة 5 وعشر دقايق", "2026-12-23 17:10"),
    ("الساعة 6 الا خمسة", "2026-12-23 17:55"), ("السبعة الا ربع المسا", "2026-12-23 18:45"),
    ("خمسة ونص وخمسة", "2026-12-23 17:35"), ("الساعة 5 ونص الا خمس دقايق", "2026-12-23 17:25"),
    ("حداشر بالليل", "2026-12-23 23:00"), ("طناشر الضهر", "2026-12-24 12:00"), ("الساعة اتنين الضهر", "2026-12-24 14:00"),
    ("الواحدة ونص الضهر", "2026-12-24 13:30"), ("عالاربعة العصر", "2026-12-23 16:00"),
    ("الجمعة عالخمسة", "2026-12-25 17:00"), ("at five", "2026-12-23 17:00"), ("tomorrow at seven", "2026-12-24 07:00"),
    ("half past five", "2026-12-23 17:30"), ("quarter to six", "2026-12-23 17:45"),
])
def test_the_hour_in_words_is_the_hour(text, want):
    assert _when(text) == want


@pytest.mark.parametrize("text", ["بعد خمس دقايق", "بعد عشر دقايق", "بعد خمسة ايام", "اتصل للست فاطمة",
                                  "خمس حبات", "كل خمس ساعات", "لوحده", "سبع مرات"])
def test_a_count_or_a_name_is_no_hour(text):
    assert W._clock(text, NOW) is None


@pytest.mark.parametrize("text, want", [
    ("يوم 31", "2026-12-31 09:00"), ("كل شهر يوم 31", "2026-12-31 09:00"), ("يوم 31 كل شهر", "2026-12-31 09:00"),
    ("يوم 15", "2027-01-15 09:00"), ("آخر الشهر", "2026-12-31 09:00"), ("اخر الشهر الساعة 5", "2026-12-31 17:00"),
    ("اول الشهر", "2027-01-01 09:00"), ("نص الشهر", "2027-01-15 09:00"), ("آخر الشهر الجاي", "2027-01-31 09:00"),
    ("end of the month", "2026-12-31 09:00"), ("كل يوم 6 المسا", "2026-12-23 18:00"),
    ("كل يوم الساعة 8 الصبح", "2026-12-24 08:00"), ("every day at 8pm", "2026-12-23 20:00"),
])
def test_a_day_of_the_month_needs_no_hour_and_every_day_is_no_day_of_it(text, want):
    assert _when(text) == want


@pytest.mark.parametrize("text, want", [
    ("الاربعا الجاي الساعة 6 المسا", "2026-12-30 18:00"),          # said on a Wednesday
    ("الأربعاء القادم الساعة 6 المسا", "2026-12-30 18:00"), ("next wednesday at 6pm", "2026-12-30 18:00"),
    ("الاربعا الساعة 6 المسا", "2026-12-23 18:00"),
    ("الخميس الجاي الساعة 6 المسا", "2026-12-24 18:00"),
])
def test_the_coming_weekday_is_never_today(text, want):
    assert _when(text) == want


@pytest.mark.parametrize("text, waking, want", [
    ("صحيني كل يوم 6 الا ربع", False, "2026-12-24 05:45"), ("صحيني بكرا عالست", False, "2026-12-24 06:00"),
    ("بكرا الساعة 6", True, "2026-12-24 06:00"), ("بكرا الساعة 6", False, "2026-12-24 18:00"),
    ("بكرا الساعة 6 المسا", True, "2026-12-24 18:00"), ("الساعة 6", True, "2026-12-23 18:00"),
])
def test_a_wake_up_on_another_day_is_in_the_morning(text, waking, want):
    assert W.local_text(W.parse_when(text, waking=waking)) == want


@pytest.mark.parametrize("text", ["اليوم الساعة 3 الصبح", "اليوم الساعة 9 الصبح"])
def test_an_hour_of_today_that_is_over_is_not_handed_to_the_model(text, monkeypatch):
    monkeypatch.setattr(W, "_parse_with_model", lambda t: "2026-12-24T03:00:00+02:00")
    assert _when(text) is None


@pytest.mark.parametrize("said, rule", [
    ("كل اتنين واربعا", "FREQ=WEEKLY;BYDAY=MO,WE"), ("كل اثنين وخميس", "FREQ=WEEKLY;BYDAY=MO,TH"),
    ("كل احد وتلاتا وخميس", "FREQ=WEEKLY;BYDAY=TU,TH,SU"), ("الاتنين والخميس", "FREQ=WEEKLY;BYDAY=MO,TH"),
    ("every monday and thursday", "FREQ=WEEKLY;BYDAY=MO,TH"), ("Mondays, Fridays", "FREQ=WEEKLY;BYDAY=MO,FR"),
    ("من الأحد للخميس", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,SU"), ("كل يوم الا الجمعة", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,SA,SU"),
    ("every weekday", "FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR"), ("كل يوم جمعة", "FREQ=WEEKLY;BYDAY=FR"),
    ("كل يومين", "FREQ=DAILY;INTERVAL=2"), ("كل 3 ايام", "FREQ=DAILY;INTERVAL=3"), ("يوم بعد يوم", "FREQ=DAILY;INTERVAL=2"),
    ("كل أسبوعين", "FREQ=WEEKLY;INTERVAL=2"), ("كل تلات ساعات", "FREQ=HOURLY;INTERVAL=3"), ("كل نص ساعة", "FREQ=MINUTELY;INTERVAL=30"),
    ("كل ساعة", "FREQ=HOURLY"), ("كل شهر يوم 31", "FREQ=MONTHLY"), ("يوميا", "FREQ=DAILY"),
    ("RRULE:FREQ=DAILY;INTERVAL=2", "FREQ=DAILY;INTERVAL=2"), ("FREQ=DAILY;INTERVAL=0", None), ("كل شوي", None),
    ("sometimes", None), ("", ""),
])
def test_a_repeat_keeps_every_day_he_said(said, rule):
    assert repeats.recurrence_rule(said) == rule


@pytest.mark.parametrize("rule", ["FREQ=DAILY;UNTIL=20261228", "RRULE:FREQ=DAILY;UNTIL=20261228T235959"])
def test_an_end_with_no_zone_is_the_end_of_that_day_on_his_clock(rule):
    at = datetime(2026, 12, 26, 20, tzinfo=USER_TZ)
    said = repeats.recurrence_rule(rule)
    rings = [at]
    while (nxt := next_occurrence(said, at, rings[-1])) is not None:
        rings.append(nxt.astimezone(USER_TZ))
    assert [r.day for r in rings] == [26, 27, 28]


def test_a_repeat_on_chosen_days_starts_on_one_of_them():
    friday = datetime(2026, 12, 25, 18, tzinfo=USER_TZ)
    first = repeats.starts("FREQ=WEEKLY;BYDAY=MO,TH", friday)
    assert first.astimezone(USER_TZ).isoformat()[:16] == "2026-12-28T18:00"
    assert repeats.starts("FREQ=DAILY", friday) == friday and repeats.starts("", friday) == friday
    assert repeats.starts("FREQ=DAILY;UNTIL=20261201T000000Z", friday) is None


@pytest.mark.parametrize("day, want", [(31, [31, 28, 31, 30]), (30, [30, 28, 30, 30]), (28, [28, 28, 28, 28])])
@pytest.mark.parametrize("rule", ["FREQ=MONTHLY", "FREQ=MONTHLY;BYMONTHDAY={day}"])
def test_a_monthly_repeat_rings_on_a_short_month_s_last_day(rule, day, want):
    first = datetime(2027, 1, day, 9, tzinfo=USER_TZ)
    for said in (rule.format(day=day), schedules.month_end_rule(rule.format(day=day), first)):
        rings = [first]
        for _ in range(3):
            rings.append(next_occurrence(said, first, rings[-1]).astimezone(timezone.utc))
        assert [r.astimezone(USER_TZ).day for r in rings] == want

"""A date said by its month or its number («5 يناير», "January 5", "15/12", "the 5th"), read by
the code before any clock reads the number as an hour."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import NamedTuple, Optional

_MONTHS = {
    1: ("january", "jan", "يناير", "كانون الثاني", "كانون التاني", "كانون ثاني", "كانون تاني"),
    2: ("february", "feb", "فبراير", "شباط"),
    3: ("march", "mar", "مارس", "اذار"),
    4: ("april", "apr", "ابريل", "نيسان"),
    5: ("may", "مايو", "ايار"),
    6: ("june", "jun", "يونيو", "يونيه", "حزيران"),
    7: ("july", "jul", "يوليو", "يوليه", "تموز"),
    8: ("august", "aug", "اغسطس", "اب"),
    9: ("september", "sept", "sep", "سبتمبر", "ايلول"),
    10: ("october", "oct", "اكتوبر", "تشرين الاول", "تشرين اول"),
    11: ("november", "nov", "نوفمبر", "تشرين الثاني", "تشرين التاني", "تشرين ثاني", "تشرين تاني"),
    12: ("december", "dec", "ديسمبر", "كانون الاول", "كانون اول"),
}
# Said alone these two are either of two months: a date, but not one the code can pick.
_EITHER = ("كانون", "تشرين")
_NUMBER_OF = {name: n for n, names in _MONTHS.items() for name in names}
_NAMES = "|".join(sorted(map(re.escape, (*_NUMBER_OF, *_EITHER)), key=len, reverse=True))
# «اب» is a father and "may", "march" are verbs: these name a month only with its day.
_NAMES_ALONE = [n for n in _NUMBER_OF if len(n) > 3 and n != "march"]
_DAY = r"(?<![\d:./])(\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:\s*,?\s+((?:19|20)\d{2})(?![\d:]))?"
_SHAPES = (
    # «5 يناير 2027», "the 5th of January"
    re.compile(rf"(?:\b(?:on\s+)?the\s+)?{_DAY}\s*(?:of\s+|من\s+(?:شهر\s+)?)?(?P<m>{_NAMES})(?!\w)\.?{_YEAR}"),
    # "January 5", "March 3rd, 2027"; never the hour of «5pm» or «5:30»
    re.compile(rf"(?<!\w)(?P<m>{_NAMES})\.?\s+(?:the\s+)?(\d{{1,2}})(?:st|nd|rd|th)?(?![\d:]|\s*[ap]m\b){_YEAR}"),
)
# «آخر كانون الثاني», «نص شباط», "end of January": a day of the month without its number.
_PART = re.compile(rf"(?<!\w)(?:ب)?(?P<p>اخر|اول|نص|منتصف|end of|start of|beginning of|mid(?:dle of)?)[\s-]+(?:يوم\s+)?(?:ب|من\s+)?(?:شهر\s+)?"
                   rf"(?:the\s+)?(?P<m>{_NAMES})(?!\w)\.?{_YEAR}")
_PART_DAY = {"اخر": 31, "end of": 31, "نص": 15, "منتصف": 15, "mid": 15, "middle of": 15}
# A month's name that is nothing else: said with no day of it, no hour beside it is today's.
_MONTH_ALONE = re.compile(r"(?<!\w)(?:[وبلف])?(?:" + "|".join(
    sorted((re.escape(n) for n in _NAMES_ALONE), key=len, reverse=True)) + r")(?!\w)")
_NUMERIC = re.compile(r"(?<![\d:./-])(\d{1,2})(?:/(\d{1,2})(?:/(\d{4}|\d{2}))?|([-.])(\d{1,2})\4((?:19|20)\d{2}))(?![\d:/])")
_ORDINAL = re.compile(r"\b(?:on\s+)?(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)\b")


class Said(NamedTuple):
    """What of a date was said: the text without it, and its day, month and year (0 when not said)."""
    rest: str
    day: int
    month: int = 0
    year: int = 0
    unsure: bool = False      # a month name that is two months
    last: bool = False        # the month's last day, whatever its number that year

    def on(self, year: int, month: int) -> Optional[date]:
        if self.last:
            first = date(self.year or year, self.month or month, 1)
            return (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        try:
            return date(self.year or year, self.month or month, self.day)
        except ValueError:
            return None


def _plain(text: str) -> str:
    return re.sub("[أإآ]", "ا", text)


def find(text: str) -> Optional[Said]:
    """The date in ``text`` (Western digits, lower case), or None when it names none."""
    t = _plain(text)
    for shape in _SHAPES:
        m = shape.search(t)
        if m:
            name = m.group("m")
            day, year = (g for i, g in enumerate(m.groups(), 1) if i != shape.groupindex["m"])
            return Said(t[:m.start()] + " " + t[m.end():], int(day), _NUMBER_OF.get(name, 0),
                        int(year or 0), unsure=name in _EITHER)
    m = _PART.search(t)
    if m:
        day = _PART_DAY.get(m["p"], 1)
        return Said(t[:m.start()] + " " + t[m.end():], day, _NUMBER_OF.get(m["m"], 0),
                    int(m.groups()[-1] or 0), unsure=m["m"] in _EITHER, last=day == 31)
    m = _NUMERIC.search(t)
    if m:
        year = int(m[3] or m[6] or 0)
        return Said(t[:m.start()] + " " + t[m.end():], int(m[1]), int(m[2] or m[5]),
                    year + 2000 if 0 < year < 100 else year)
    m = _ORDINAL.search(t)
    if m:
        return Said(t[:m.start()] + " " + t[m.end():], int(m[1]))
    return None


def month_alone(text: str) -> bool:
    """Whether ``text`` names a month and no day of it («بشباط الساعة ٥»)."""
    return bool(_MONTH_ALONE.search(_plain(text))) and find(text) is None


def nearest(said: Said, today: date) -> Optional[date]:
    """The one closest to today of the days ``said`` can be: a table takes past days too."""
    if said.unsure:
        return None
    if said.month:
        found = [said.on(today.year + n, 0) for n in ((0,) if said.year else (-1, 0, 1))]
    else:
        first = today.replace(day=1)
        months = [(first - timedelta(days=1)).replace(day=1), first, (first + timedelta(days=32)).replace(day=1)]
        found = [said.on(m.year, m.month) for m in months]
    days = [d for d in found if d is not None]
    return min(days, key=lambda d: abs((d - today).days)) if days else None


def past(said: Said, today: date) -> Optional[date]:
    """The last of them up to today: the day of something that happened. None when it is still to come."""
    if said.unsure:
        return None
    if said.month:
        found = [said.on(today.year - n, 0) for n in range(1 if said.year else 5)]
    else:
        months = [today.replace(day=1)]
        for _ in range(2):
            months.append((months[-1] - timedelta(days=1)).replace(day=1))
        found = [said.on(m.year, m.month) for m in months]
    return next((d for d in found if d is not None and d <= today), None)


def coming(said: Said, today: date, passed: bool) -> Optional[date]:
    """The next of them from today on; ``passed`` when its time today has gone. None when it
    cannot be: no such day, or a year already over."""
    if said.unsure:
        return None
    first = today + timedelta(days=1) if passed else today
    if said.month:
        years = (said.year,) if said.year else range(first.year, first.year + 5)
        found = [said.on(y, 0) for y in years]
    else:
        found = [said.on(first.year + (first.month + n - 1) // 12, (first.month + n - 1) % 12 + 1) for n in range(13)]
    return next((d for d in found if d is not None and d >= first), None)

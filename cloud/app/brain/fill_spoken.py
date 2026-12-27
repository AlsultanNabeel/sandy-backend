"""What a fill reads in the way he talks (`fill_values`): the day he names in words («بعد بكرا»,
«الخميس الجاي», "January 5"), a number said as a word («لأربعة», «شخصين», "two people"), and his
own words one after the other («باسم عمر خالد»), all by the code alone."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Dict, List, Optional, Tuple

from app.brain import when
from app.utils import calendar_date
from app.utils.arabic_days import DAY_NAME_TO_WEEKDAY
from app.utils.time import USER_TZ

# His words of one message in a row, and what parts them where something else stood.
RUN, APART = "run", "|"

_WEEKDAYS = "|".join(sorted(map(re.escape, DAY_NAME_TO_WEEKDAY), key=len, reverse=True))
_DAY = re.compile(
    r"(?<!\w)[لبف]?(?P<day>"
    r"بعد\s(?:بكر[اهة]|غدا?)|بكر[اهة]|غدا|اليوم|بعد\s(?:يومين|\d{1,2}\s(?:ايام|أيام|يوم))|"
    r"(?:the\s)?day after tomorrow|tomorrow|today|in\s(?:two|\d{1,2})\sdays|"
    rf"(?:(?:next|this|last)\s)?(?:{_WEEKDAYS})(?:\s(?:الجاي[ةه]?|القادم[ةه]?|الماضي[ةه]?|(?:اللي\s)?(?:فات|فاتت)))?"
    r")(?!\w)")
_NUMBERS = {"واحد": 1, "وحده": 1, "اتنين": 2, "اثنين": 2, "تنتين": 2, "ثنتين": 2, "تلات": 3, "تلاته": 3, "ثلاث": 3,
            "ثلاثه": 3, "اربع": 4, "اربعه": 4, "خمس": 5, "خمسه": 5, "ست": 6, "سته": 6, "سبع": 7, "سبعه": 7,
            "تمن": 8, "تمنيه": 8, "تمانيه": 8, "ثمانيه": 8, "تسع": 9, "تسعه": 9, "عشر": 10, "عشره": 10,
            "شخصين": 2, "نفرين": 2, "تذكرتين": 2, "غرفتين": 2, "ليلتين": 2, "حبتين": 2, "قطعتين": 2, "نسختين": 2,
            "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
            "ten": 10, "eleven": 11, "twelve": 12}
_NUMBER = re.compile(rf"(?<!\w)(?P<before>و?[لبف]?)(?P<n>{'|'.join(sorted(_NUMBERS, key=len, reverse=True))})(?!\w)")
_PART = re.compile(r"((?:الساع[ةه]|ساع[ةه])\s\d{1,2})\s?و\s?(نص|نصف|ربع|تلت|ثلث)(?!\w)")
_MINUTES = {"نص": 30, "نصف": 30, "ربع": 15, "تلت": 20, "ثلث": 20}


def days(text: str) -> Tuple[List[Tuple[str, str]], str]:
    """Each day ``text`` names in words, as he said it and as YYYY-MM-DD, and the text without them. A day
    and month with no year is the next one to come."""
    out = []
    text = re.sub(r"\s+", " ", text.lower())
    for m in _DAY.finditer(text):
        day = when.parse_day(m.group("day"))
        if day:
            out.append((m.group("day"), day.isoformat()))
    rest, today = _DAY.sub(" ", text), datetime.now(USER_TZ).date()
    while (said := calendar_date.find(rest)) is not None:
        day = calendar_date.nearest(said, today) if said.year else calendar_date.coming(said, today, False)
        if said.month and day:
            out.append((day.isoformat(), day.isoformat()))
        rest = said.rest
    return out, rest


def day(text: str) -> Optional[str]:
    """The day ``text`` is, when it says a day and nothing else."""
    found, rest = days(text)
    return found[0][1] if len(found) == 1 and not rest.strip() else None


def in_figures(text: str) -> str:
    """``text`` with the numbers he said as words in figures, and the half of an hour as minutes."""
    figures = _NUMBER.sub(lambda m: f"{_NUMBERS[m.group('n')]} ", text)
    return _PART.sub(lambda m: f"{m.group(1)}:{_MINUTES[m.group(2)]}", figures)


def words(text: str) -> str:
    """The words of ``text`` alone, one space between them."""
    return " ".join(re.findall(rf"[^\W_]+|\{APART}", text))


def follows(run: str, his: List[Dict[str, str]]) -> bool:
    """Whether the words of ``run`` stand one after the other in a message of his; the first may
    carry «ل», «ب» or «و» («لعمر خالد»)."""
    found = re.compile(rf"(?<!\S)[ولبف]?{re.escape(run)}(?!\S)")
    return any(v["kind"] == RUN and found.search(v["norm"]) for v in his)

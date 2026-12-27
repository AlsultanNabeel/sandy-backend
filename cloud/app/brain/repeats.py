"""How often something repeats, from a name, his words or an RRULE, as the one rule the schedule
runner counts by."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional

from dateutil.rrule import rrulestr

from app.brain import lang, when
from app.utils.arabic_days import DAY_NAME_TO_WEEKDAY
from app.utils.nlp_normalizer import LATIN_DIGITS
from app.utils.time import USER_TZ

NAMED = {"daily": "FREQ=DAILY", "weekly": "FREQ=WEEKLY",
         "monthly": "FREQ=MONTHLY", "yearly": "FREQ=YEARLY"}
_UNIT = {"daily": "daily", "day": "daily", "days": "daily", "يوم": "daily", "ايام": "daily", "يوميا": "daily",
         "weekly": "weekly", "week": "weekly", "weeks": "weekly", "اسبوع": "weekly", "اسابيع": "weekly",
         "اسبوعيا": "weekly", "monthly": "monthly", "month": "monthly", "months": "monthly", "شهر": "monthly",
         "شهور": "monthly", "اشهر": "monthly", "شهريا": "monthly", "yearly": "yearly", "year": "yearly",
         "years": "yearly", "سنه": "yearly", "سنين": "yearly", "سنوات": "yearly", "سنويا": "yearly"}
_ELAPSED = {"hour": "HOURLY", "hours": "HOURLY", "hourly": "HOURLY", "ساعه": "HOURLY", "ساعات": "HOURLY",
            "minute": "MINUTELY", "minutes": "MINUTELY", "دقيقه": "MINUTELY", "دقايق": "MINUTELY",
            "دقائق": "MINUTELY"}
_TWICE = {"يومين": "FREQ=DAILY", "اسبوعين": "FREQ=WEEKLY", "شهرين": "FREQ=MONTHLY", "سنتين": "FREQ=YEARLY",
          "ساعتين": "FREQ=HOURLY", "دقيقتين": "FREQ=MINUTELY"}
_COUNT = {"تلات": 3, "ثلاث": 3, "تلت": 3, "اربع": 4, "خمس": 5, "ست": 6, "سبع": 7, "تمان": 8, "تمن": 8, "ثمان": 8,
          "عشر": 10, "نص": 0, "ربع": 0, "other": 2, "second": 2, "two": 2, "three": 3, "four": 4, "six": 6}
_BYDAY = ("MO", "TU", "WE", "TH", "FR", "SA", "SU")
_GROUPS = {"weekday": [0, 1, 2, 3, 4], "weekdays": [0, 1, 2, 3, 4], "weekend": [5, 6], "weekends": [5, 6]}
_EVERY_OTHER = re.compile(r"(?<!\w)(?:يوم بعد يوم|يوم اه ويوم لا|يوم ويوم لا|every other day)(?!\w)")
_BUT = re.compile(r"(?<!\w)(?:ما عدا|ماعدا|عدا|الا|غير|except|but)(?!\w)")


def _plain(text: str) -> str:
    text = re.sub("[أإآ]", "ا", str(text or "").translate(LATIN_DIGITS).strip().lower())
    return re.sub(r"[ًٌٍَُِّْـ]", "", text).replace("ة", "ه")


_DAY_OF = {_plain(name): n for name, n in DAY_NAME_TO_WEEKDAY.items()}
_DAY_OF.update({"تنين": 0, "التنين": 0, "الاربع": 2, "احاد": 6})


def _day(word: str) -> Optional[int]:
    """The weekday ``word`` names, with «و», «ل», «ب» or an English plural on it."""
    for form in (word, word[1:] if word[:1] in "ولب" else "", "ال" + word[2:] if word.startswith("لل") else "",
                 word[:-1] if word.endswith("s") else ""):
        if form in _DAY_OF:
            return _DAY_OF[form]
    return None


def _days(text: str) -> List[int]:
    """Every weekday said, a stretch of them («من الأحد للخميس») whole."""
    words = re.sub(r"[،,/&.()]", " ", text).split()
    found = [d for w in words for d in _GROUPS.get(w, [_day(w)]) if d is not None]
    if len(found) == 2 and re.search(r"(?<!\w)(?:من|from)\s.*(?:\sلل|\sل|\sالى\s|\sلحد\s|\sto\s|\still\s)", text):
        first, last = found
        return [(first + n) % 7 for n in range((last - first) % 7 + 1)]
    return found


def _weekly(days: List[int]) -> str:
    return "FREQ=WEEKLY;BYDAY=" + ",".join(_BYDAY[d] for d in sorted(set(days)))


def _spoken(value: str) -> Optional[str]:
    """«كل اتنين واربعا»، «كل يوم الا الجمعة»، «كل يومين»، "every monday and thursday"."""
    text = _plain(value)
    if _EVERY_OTHER.search(text):
        return "FREQ=DAILY;INTERVAL=2"
    but = _BUT.search(text)
    if but and _days(text[but.end():]):
        left = set(range(7)) - set(_days(text[but.end():]))
        return _weekly(sorted(left)) if left else None
    m = re.match(r"(?:every|each|كل|on|ايام|من|from)\s+(.+)$", text)
    what = (m[1] if m else text).split()
    days = _days(text)
    if days:
        return _weekly(days) if len(set(days)) < 7 else NAMED["daily"]
    if not m:
        return NAMED.get(_UNIT.get(text, ""))
    if what[0] in _TWICE:
        return _TWICE[what[0]] + ";INTERVAL=2"
    if len(what) > 1 and (what[0].isdigit() or what[0] in _COUNT):
        n = int(what[0]) if what[0].isdigit() else _COUNT[what[0]]
        if n == 0:
            return f"FREQ=MINUTELY;INTERVAL={30 if what[0] == 'نص' else 15}" if what[1] == "ساعه" else None
        freq = NAMED[_UNIT[what[1]]] if what[1] in _UNIT else f"FREQ={_ELAPSED[what[1]]}" if what[1] in _ELAPSED else ""
        return freq and (f"{freq};INTERVAL={n}" if n > 1 else freq) or None
    if what[0] in _UNIT:
        return NAMED[_UNIT[what[0]]]
    return f"FREQ={_ELAPSED[what[0]]}" if what[0] in _ELAPSED else None


def _whole_end(rule: str) -> str:
    """UNTIL as the parser wants it, on the universal clock: a bare day is kept to its end, and
    an hour with no zone is on his clock."""
    m = re.search(r"UNTIL=(\d{8})(?:T(\d{6}))?(?=;|$)", rule)
    if not m:
        return rule
    at = datetime.strptime(m[1] + (m[2] or "235959"), "%Y%m%d%H%M%S").replace(tzinfo=USER_TZ)
    return f"{rule[:m.start()]}UNTIL={at.astimezone(timezone.utc):%Y%m%dT%H%M%SZ}{rule[m.end():]}"


def recurrence_rule(value: str) -> Optional[str]:
    """RRULE for a named repeat, his words or a raw rule; None when unreadable, by the same
    parser the schedule runner uses, so a rule saved here is one it can repeat."""
    v = str(value or "").strip()
    if not v:
        return ""
    rule = v.upper().removeprefix("RRULE:").strip().rstrip(";")
    if not rule.startswith("FREQ="):
        return NAMED.get(v.lower()) or _spoken(v)
    try:
        rule = _whole_end(rule)
        if re.search(r"INTERVAL=0*(?:;|$)", rule):
            return None                      # it would never come to a next time
        rrulestr(rule, dtstart=datetime.now(timezone.utc))
    except (ValueError, TypeError):
        return None
    return rule


def said(rule: str) -> str:
    """A rule as she says it: «كل يوم», «كل الاثنين والأربعاء»; "" for one with no short name."""
    if rule in NAMED.values():
        return lang.say("repeat_" + rule.removeprefix("FREQ=").lower())
    if rule.startswith("FREQ=MONTHLY;BYMONTHDAY="):
        return lang.say("repeat_monthly")
    m = re.fullmatch(r"FREQ=WEEKLY;BYDAY=([A-Z,]+)", rule)
    if not m:
        return ""
    names = [when.day_name(_BYDAY.index(d)) for d in m[1].split(",") if d in _BYDAY]
    if len(names) > 1:
        return lang.say("repeat_on", days=lang.say("days_and", days=lang.say("sep").join(names[:-1]), last=names[-1]))
    return lang.say("repeat_on", days=names[0]) if names else ""


def starts(rule: str, at: datetime) -> Optional[datetime]:
    """The first time ``rule`` rings from ``at`` on: «كل اثنين وخميس» said on a Friday starts on
    Monday. None when it is over before that."""
    from app.services.schedule_runner import next_occurrence

    return next_occurrence(rule, at, at - timedelta(seconds=1)) if rule else at


_WEEK = re.compile(r"FREQ=WEEKLY;BYDAY=([A-Z,]+)(?:;BYHOUR=\d+)?(?:;BYMINUTE=\d+)?")


def from_now(rule: str, at: datetime, words: str = "") -> datetime:
    """Where a repeat set now is counted from. «كل أحد وأربعا الساعة ١٠» said on a Sunday evening is
    read as an hour on Sunday, the next one a week away, and Wednesday's meeting went by unsaid
    (27 Dec 2026): when the day in ``words`` is only one of the repeat's own, or there is none, it
    is counted from today at that hour. A date he gave («من ٣ شباط», «الجاي») stays the start."""
    week = _WEEK.fullmatch(rule)
    if not (week or (rule == NAMED["daily"] and not words)) or when.names_a_date(words):
        return at
    day = when.find_day_in_text(when.in_digits(words))
    if words and (day is None or _BYDAY[day] not in week[1].split(",")):
        return at
    here = at.astimezone(USER_TZ)
    now = datetime.now(USER_TZ)
    today = here.replace(year=now.year, month=now.month, day=now.day)
    return min(at, (today if today > now else today + timedelta(days=1)).astimezone(timezone.utc))

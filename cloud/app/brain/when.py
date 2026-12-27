"""Times the model hands the tools: `when`, `due`, `since`/`until`, `period`."""

from __future__ import annotations

import json
import logging
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from app.brain import lang
from app.brain.matching import match_key
from app.utils.arabic_days import (
    WEEKDAY_TO_AR_NAME, find_day_in_text, has_explicit_time, next_weekday_date, parse_date_from_text,
    resolve_day_name_to_iso,
)
from app.utils import calendar_date
from app.utils.nlp_normalizer import normalize_user_message
from app.utils.time import USER_TZ
from app.utils.time_awareness import plausible_future_iso
from app.utils.nlp_normalizer import LATIN_DIGITS
from app.utils.spoken_hours import in_digits

logger = logging.getLogger(__name__)

PERIODS = ("today", "yesterday", "week", "last_week", "month", "last_month", "year")
# A date the model sends further than this from today is asked about, never read.
FAR = timedelta(days=366)


_PARSE_SYSTEM = (
    "Convert reminder/time expressions to JSON only."
    "Return fields: success (boolean), remind_at_iso (string|null), intent (one of 'reminder','calendar','task','unknown'), reason (string), original_text (string)."
    "If no time can be inferred set success=false and provide a reason."
    "If a date is given but no time, default to 09:00:00 in the user's timezone."
    "Use the provided current datetime as reference and output full ISO format."
)


def _parse_with_model(text: str) -> Optional[str]:
    """ISO in the user's zone for a time expression: a bare weekday without a
    model, else one JSON call. None when unreadable or in the past."""
    normalized = normalize_user_message(text)
    if not normalized:
        return None
    now = datetime.now(USER_TZ)
    day = resolve_day_name_to_iso(normalized)
    if day and datetime.fromisoformat(day) > now:
        return day
    from app.brain import background
    from app.utils.user_profiles import current_user_id

    try:
        response = background.call(
            "when", [{"role": "system", "content": _PARSE_SYSTEM},
                     {"role": "user", "content": (f"current_datetime={now.isoformat()}\n"
                                                  f"raw_text={text}\n"
                                                  f"normalized_text={normalized}")}],
            priority=background.DIRECT, user_id=current_user_id(), temperature=0,
            max_tokens=140,
            response_format={"type": "json_object"})
        payload = json.loads(response.choices[0].message.content or "{}")
        iso_value = str(payload.get("remind_at_iso") or "").strip()
        if not payload.get("success") or not iso_value:
            logger.info("[brain] time not parsed by the model")
            return None
        dt = _aware(datetime.fromisoformat(iso_value)).astimezone(USER_TZ)
    except Exception as exc:  # noqa: BLE001 — provider boundary; the caller refuses instead
        logger.warning("[brain] time parse failed: %s", exc)
        return None
    return dt.isoformat() if dt >= now else None


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def aware_utc(dt: datetime) -> datetime:
    """Stored times come back naive UTC from Mongo."""
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def local_text(dt: Optional[datetime]) -> str:
    """How the reply names a time: his clock, never UTC."""
    if dt is None:
        return ""
    return aware_utc(dt).astimezone(USER_TZ).strftime("%Y-%m-%d %H:%M")


_DAYS_EN = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def day_name(weekday: int) -> str:
    return _DAYS_EN[weekday] if lang.current() == lang.EN else WEEKDAY_TO_AR_NAME[weekday]


def said_day(day: date, today: Optional[date] = None) -> str:
    """A day as people say it: «اليوم», «بكرا», «الخميس»; its date too when it is not this near."""
    today = today or datetime.now(USER_TZ).date()
    away = (day - today).days
    near = {-1: "day_yesterday", 0: "day_today", 1: "day_tomorrow"}.get(away)
    if near:
        return lang.say(near)
    shown = f"{lang.number(day.day)} {lang.MONTHS[lang.current()][day.month - 1]}"
    if day.year != today.year and abs(away) > 60:
        shown += f" {lang.number(day.year)}"
    return shown if away < 0 or away > 60 else f"{day_name(day.weekday())} {shown}"


def said(dt: Optional[datetime]) -> str:
    """A moment on his clock as people say it: «بكرا ٩ الصبح», "Thursday 31 Dec at 6 PM"."""
    if dt is None:
        return ""
    at = aware_utc(dt).astimezone(USER_TZ)
    return lang.say("time_on", day=said_day(at.date()), clock=lang.clock(at.hour, at.minute))


_RELATIVE = re.compile(r"بعد|دقيق|دقايق|ساعات|ساعتين|يومين|أيام|ايام|اسبوع|أسبوع|شهر"
                       r"|\bin\s+(?:an?|\d+)\b|\bminutes?\b|\bhours?\b|\bdays?\b|\bweeks?\b")
# The number after «الساعة»/«عال»/«at» is the hour; a bare number is only when there is none.
_MARKED = re.compile(r"(?:عال|ع ال|على ال|الساعة|الساعه|ساعة|ساعه|\bat)\s*(\d{1,2})(?:[:.](\d{2}))?")
_BARE = re.compile(r"(?<![\d:.])(\d{1,2})(?:[:.](\d{2}))?(?![\d:.])")
# «يوم 15»، «15 بالشهر»: a day of the month, not an hour («اليوم 5» is today at 5).
_MONTH_DAY = re.compile(r"(?<!ال)(?:\bيوم|\bبيوم)\s*(\d{1,2})(?![\d:.])|(\d{1,2})\s*(?:بالشهر|من الشهر|الشهر)")
# Whole words only: «مع» is not «م», «صالة» is not «ص».
_MORNING = {"الصبح", "صبح", "الصباح", "صباح", "صباحا", "صباحاً", "الفجر", "ص", "am", "morning"}
_EVENING = {"المسا", "المساء", "مسا", "مساء", "مساءً", "مساءا", "بالليل", "الليل", "ليلا", "العصر", "عصرا",
            "المغرب", "العشا", "الليله", "الليلة", "م", "pm", "afternoon", "evening", "tonight", "night"}
_NOON = {"الظهر", "الضهر", "ظهرا", "ضهرا", "noon"}
_NIGHT = {"بالليل", "الليل", "ليلا", "الليله", "الليلة", "night", "tonight", "midnight"}
_TODAY = {"اليوم", "النهارده", "النهاردة", "today", "tonight", "الليله", "الليلة"}
# Each with the space some write inside it («و ربع»), and what it adds to the hour.
_PARTS = ((re.compile(r"\bو\s?نصف?\b|\band a half\b"), 30), (re.compile(r"\bو\s?ربع\b"), 15),
          (re.compile(r"\bو\s?(?:ثلث|تلت)\b"), 20), (re.compile(r"\b[اإ]لا\s?ربع\b"), -15),
          (re.compile(r"\b[اإ]لا\s?(?:ثلث|تلت)\b"), -20))
_PART_FIRST = re.compile(r"\b(half|(?:a\s)?quarter)\s(past|to)\s(?=\d)")
_AFTER_TOMORROW = re.compile(r"\bبعد\s(?:بكر[اهة]|غدا?ً?)(?!\w)|\b(?:the\s)?day after tomorrow\b")
# A day behind us: said with an hour it is no time to remind at, and a table wants the day.
_YESTERDAY = re.compile(r"(?<!\w)(?:امبارح|مبارح|[اأ]مس|البارح[ةه]|yesterday)(?!\w)")
_BEFORE_YESTERDAY = re.compile(r"(?<!\w)[اأ]ول\s(?:امبارح|مبارح|[اأ]مس)(?!\w)|\b(?:the\s)?day before yesterday\b")
_PAST = re.compile(r"\blast\s(?=\w+day\b|(?:mon|tue|wed|thu|fri|sat|sun)\b)|(?<!\w)الماضي[ةه]?(?!\w)"
                   r"|(?<!\w)(?:اللي\s)?(?:فات|فاتت|الفايت[ةه]?)(?!\w)")
# «الخميس الجاي» said on a Thursday is the one after.
_COMING = re.compile(r"(?<!\w)(?:الجاي[ةه]?|القادم[ةه]?|المقبل[ةه]?)(?!\w)|\bnext\b")
# «كل يوم 6»: how often it repeats is told apart (`repeats`), and its «يوم» names no day.
_HOW_OFTEN = re.compile(r"(?<!\w)(?:كل\s+(?:يوم|[اأ]سبوع|شهر|سن[ةه])|يوميا|every\s+(?:day|week|month|year)|daily)(?!\w)")
# «آخر الشهر»، «نص الشهر الجاي»: the day of the month it is.
_PART_OF_MONTH = re.compile(r"(?<!\w)(?:ب)?([اأآ]خر|[اأ]ول|نص|end of|start of|beginning of)\s+(?:ال|the\s+)?"
                            r"(?:شهر|month)(\s+(?:الجاي|القادم|التاني))?(?!\w)")
# An hour with no part of the day for a wake-up on another day, or every day, is the morning's.
WAKING = re.compile(r"(?<!\w)(?:صح[يّ]+ني|فيق[يو]*ني|wake)(?!\w)")
# «بكرا بعد ٦», «بعد الساعة ٦»: the hour itself, where «بعد ٦ ساعات» counts from now.
_AFTER_HOUR = re.compile(r"(?<!\w)بعد\s+(?:(?:ال)?ساع[ةه]\s+)?(\d{1,2}(?:[:.]\d{2})?)(?![\d:.])"
                         r"(?!\s*(?:دق|ساع|يوم|[اأ]?يام|[اأ]سبوع|[اأ]سابيع|شهر|شهور|[اأ]شهر|سن))")
_AFTER_THE_HOUR = re.compile(r"(?<!\w)بعد\s+(?:ال)?ساع[ةه]\s+(?=\d)")
# «ليلة السفر ٩ المسا», «قبل العيد الساعة ٥», "the day before the trip at 9": a day counted from
# something of his.
_BY_ANOTHER = re.compile(r"(?<!\w)[وب]?(?:قبل|بعد|ليل[ةه]|عشي[ةه]|يوم|نهار|before|after|(?:day|night|morning|evening)\s+of)\s+"
                         r"(?:the\s+|my\s+|يوم\s+|ليل[ةه]\s+)?([^\W\d]+)")
# What follows those words and is a part of any day, a count or a day of its own, not such a thing.
_ANY_DAYS = re.compile(r"(?:ال)?(?:صبح|صباح|فجر|ض[هح]ر|ظهر|عصر|مغرب|مسا[ءً]*|عشا[ءً]*|ليل|غدا[ءً]*|فطور|فطار|ترويق[ةه]|سحور|دوام|شغل|نوم|"
                       r"صلا[ةه]|جيم|قهو[ةه]|مدرس[ةه]|جامع[ةه]|دقيق[ةه]|دقايق|دقائق|ساع[ةه]|ساعات|ساعتين|نص|نصف|ربع|ثلث|تلت|شوي|شوي[ةه]|"
                       r"يوم|يومين|[اأ]يام|[اأ]سبوع|[اأ]سبوعين|[اأ]سابيع|شهر|شهرين|شهور|[اأ]شهر|سن[ةه]|ما|كم|كل|هيك|هاد|هلق|هلا|"
                       r"بكر[اةه]|غدا?ً?|اليوم|امبارح|مبارح|[اأ]مس)"
                       r"|the|a|an|today|tomorrow|midnight|noon|work|school|lunch|dinner|breakfast|sleep|bed|half|quarter|"
                       r"minutes?|hours?|days?|weeks?|months?|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve")
_TOMORROW = {"بكرا", "بكرة", "بكره", "غدا", "غداً", "tomorrow"}


def _spaced(text: str) -> str:
    """His words as the readers here take them: Western digits, lower case, and the hour of
    «5pm», «5:30am» apart from its half of the day."""
    t = " " + str(text or "").translate(LATIN_DIGITS).strip().lower() + " "
    return re.sub(r"(\d)\s*([ap])\.?m\b\.?", r"\1 \2m", t)


def _month_day(day: int, minutes: int, now: datetime) -> Optional[date]:
    """That day of this month when its time is still ahead, else of the next month that has it."""
    year, month = now.year, now.month
    for _ in range(13):
        try:
            d = date(year, month, day)
        except ValueError:
            d = None
        if d is not None and datetime(d.year, d.month, d.day, tzinfo=USER_TZ) + timedelta(minutes=minutes) > now:
            return d
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return None


def hours_said(hour: int, words: Set[str]) -> List[int]:
    """The hours of the day «الساعة ``hour``» may be with ``words`` around it: one when they say
    which part of the day, both when nothing does."""
    if hour == 12:
        # «12 الظهر» is noon; «12 بالليل», «12 الصبح» and "12 am" are midnight.
        return [0] if words & (_NIGHT | _MORNING) else [12]
    if hour < 5 and words & _NIGHT:
        return [hour]                                    # «1 بالليل» is after midnight
    if hour > 12 or words & _MORNING:
        return [hour]
    if words & _NOON:
        return [hour + 12 if hour < 7 else hour]         # «2 الضهر» is 14, «11 الضهر» still 11
    if words & _EVENING:
        return [hour % 12 + 12]
    return [hour % 12, hour % 12 + 12]


def on_the_clock(hour: int, part: str) -> int:
    """«٩ بالليل» as an hour of the day (21); with no part of the day, the hour as it was said."""
    return hours_said(hour, {part})[0] if part else hour


def _part_of_month(m: re.Match, minutes: int, now: datetime) -> Optional[date]:
    """The day «أول/نص/آخر الشهر» is: this month's while still ahead, else the next one's."""
    first = now.date().replace(day=1)
    ahead = [first]
    for _ in range(2):
        ahead.append((ahead[-1] + timedelta(days=32)).replace(day=1))
    for start in ahead[1:2] if m[2] else ahead[:2]:
        day = (start if m[1].endswith("ول") or m[1].startswith(("start", "beg")) else start.replace(day=15)
               if m[1] == "نص" else (start + timedelta(days=32)).replace(day=1) - timedelta(days=1))
        if datetime(day.year, day.month, day.day, tzinfo=USER_TZ) + timedelta(minutes=minutes) > now:
            return day
    return None


def _clock(text: str, now: Optional[datetime] = None) -> Optional[datetime]:
    return _read_clock(text, now)[1]


def by_another(text: str) -> bool:
    """Whether the words count the day from something that is no date («ليلة السفر», «قبل العيد»)
    and name no other day, or name a month without its day: an hour beside them is no hour of
    today, which is what the clock would have made of it (27 Dec 2026)."""
    t = in_digits(_spaced(text))
    if calendar_date.month_alone(t):
        return True
    named = [m[1] for m in _BY_ANOTHER.finditer(t) if not _ANY_DAYS.fullmatch(m[1])
             and find_day_in_text(m[1]) is None]
    if not named or calendar_date.find(t) or _MONTH_DAY.search(t) or _PART_OF_MONTH.search(t):
        return False
    words = set(re.sub(r"[^\w\s]", " ", t).split())
    return find_day_in_text(" ".join(words)) is None and not words & (_TOMORROW | _TODAY)


def names_a_date(text: str) -> bool:
    """Whether the words give one day of the calendar («٣ شباط», «يوم ١٥», «الأحد الجاي», «بكرا»),
    not only a day of the week."""
    t = in_digits(_spaced(text))
    return bool(_is_iso(str(text or "").strip()) or calendar_date.find(t) or _MONTH_DAY.search(_HOW_OFTEN.sub(" ", t))
                or _PART_OF_MONTH.search(t) or _COMING.search(t) or _AFTER_TOMORROW.search(t)
                or set(re.sub(r"[^\w\s]", " ", t).split()) & (_TOMORROW | _TODAY))


def _read_clock(text: str, now: Optional[datetime] = None, waking: bool = False,
                every: bool = False) -> Tuple[bool, Optional[datetime]]:
    """(whether the words name an hour, the next such moment or None when it is over): «عالخمسة»،
    «الساعة ٥ ونص»، «بكرا الساعة ٨ الصبح»، «الجمعة الساعة 5»، «يوم 15 الساعة 5». With no morning/evening word, the nearest one still ahead
    (5 → 17:00 after 5am); on another day 1–6 is the afternoon and 7–11 the morning, and a
    day named keeps the time on that day; a wake-up then, or every day, is in the morning."""
    t = in_digits(_spaced(text))
    waking = waking or bool(WAKING.search(t))
    t, often = _HOW_OFTEN.subn(" ", t)
    month_part = _PART_OF_MONTH.search(t)
    if month_part:
        t = t[:month_part.start()] + " " + t[month_part.end():]
    said = calendar_date.find(t)
    if said is not None:
        t = " " + said.rest + " "
    month_day = None if said else _MONTH_DAY.search(t)
    if month_day:
        t = t[:month_day.start()] + " " + t[month_day.end():]
    if _behind(t, now or datetime.now(USER_TZ)):
        return False, None
    t, later = _AFTER_TOMORROW.subn(" ", t)
    t = _AFTER_THE_HOUR.sub("الساعة ", t)
    if later or said or month_day or month_part or find_day_in_text(t) is not None or set(t.split()) & (_TOMORROW | _TODAY):
        t = _AFTER_HOUR.sub(r"الساعة \1", t)
    if _RELATIVE.search(t):
        return False, None
    part = _PART_FIRST.search(t)
    if part:
        t = t[:part.start()] + "at " + t[part.end():]
    m = _MARKED.search(t) or _BARE.search(t)
    if not m or not 0 <= int(m.group(1)) <= 23:
        return False, None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    if part:
        minute += (30 if part[1] == "half" else 15) * (1 if part[2] == "past" else -1)
    else:
        minute += next((n for said_so, n in _PARTS if said_so.search(t)), 0)
    words = set(re.sub(r"[^\w\s]", " ", t).split())
    hours = hours_said(hour, words)
    now = (now or datetime.now(USER_TZ)).astimezone(USER_TZ)
    weekday = find_day_in_text(" ".join(words))
    if waking and (often or every or later or weekday is not None or month_day or said or words & _TOMORROW) and hour < 12:
        hours = hours[:1]
    if month_part:
        first = _part_of_month(month_part, min(hours) * 60 + minute, now)
        if first is None:
            return False, None
        days = [first]
    elif month_day:
        first = _month_day(int(month_day.group(1) or month_day.group(2)), min(hours) * 60 + minute, now)
        if first is None:
            return False, None
        days = [first]
    elif said is not None:
        at = timedelta(hours=min(hours), minutes=minute)
        midnight = datetime(now.year, now.month, now.day, tzinfo=USER_TZ)
        first = calendar_date.coming(said, now.date(), passed=midnight + at <= now)
        if first is None:
            return False, None
        days = [first]
    elif weekday is not None:
        # That weekday: today only while the time is still ahead, else next week.
        first = next_weekday_date(weekday, reference=now.date(), allow_today=not _COMING.search(t))
        days = [first, first + timedelta(days=7)]
    else:
        ahead = 2 if later else 1 if words & _TOMORROW else 0
        first = now.date() + timedelta(days=ahead)
        days = [first, first + timedelta(days=1)]
        if ahead or (words & _TODAY and not (words & _NIGHT and max(hours) < 5)):
            # The day he named, never the one after it («اليوم الساعة 3» at four is over);
            # tonight's one o'clock is tomorrow's date.
            days = [first]
    for d in days:
        if len(hours) == 2 and d != now.date():
            # Another day with no morning/evening word: 1–6 is the afternoon, 7–11 the morning.
            hours = [hours[1]] if 1 <= hour <= 6 else [hours[0]]
        for h in hours:
            at = datetime(d.year, d.month, d.day, tzinfo=USER_TZ) + timedelta(hours=h, minutes=minute)
            if at > now:
                return True, at.astimezone(timezone.utc)
    return True, None


def _behind(t: str, now: datetime) -> Optional[date]:
    """The day before today that ``t`` names («امبارح», «الجمعة الماضية», "last friday")."""
    today = now.astimezone(USER_TZ).date()
    if _BEFORE_YESTERDAY.search(t):
        return today - timedelta(days=2)
    if _YESTERDAY.search(t):
        return today - timedelta(days=1)
    weekday = find_day_in_text(t)
    if weekday is None or not _PAST.search(t):
        return None
    return today - timedelta(days=(today.weekday() - weekday) % 7 or 7)


def _aware(dt: datetime) -> datetime:
    return dt.replace(tzinfo=USER_TZ) if dt.tzinfo is None else dt


def _is_iso(text: str) -> bool:
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


# «now» as the whole of a time («remind me now», «ذكّرني هلّق»): it rings at the next minute.
_NOW = {"now", "right now", "immediately", "right away", "هلق", "هلا", "هسا", "هسه", "حين",
        "حالا", "فورا", "دغري"}
NOW_DELAY = timedelta(minutes=1)


def is_now(text: str) -> bool:
    return match_key(str(text or "")) in _NOW


def _day_of_month(t: str) -> Optional[date]:
    """The day of «يوم 31» or «آخر الشهر» said with no hour, its nine in the morning still ahead."""
    t = _HOW_OFTEN.sub(" ", t)
    if has_explicit_time(t):
        return None
    now = datetime.now(USER_TZ)
    part = _PART_OF_MONTH.search(t)
    if part:
        return _part_of_month(part, 9 * 60, now)
    m = _MONTH_DAY.search(t)
    return _month_day(int(m[1] or m[2]), 9 * 60, now) if m else None


def parse_when(text: str, *, due: bool = False, waking: bool = False,
               every: bool = False) -> Optional[datetime]:
    """A future moment (UTC) from ISO or words ("بكرا الساعة 5"), else None. A date with no hour
    is nine that morning: a ``due`` of today keeps it though it has gone (it is due that day),
    a reminder never rings in the past, so it is None and he is asked for the hour. ``waking``: it
    is to wake him, ``every``: it repeats."""
    text = str(text or "").strip()
    if not text:
        return None
    if plausible_future_iso(text):
        dt = _aware(datetime.fromisoformat(text.replace("Z", "+00:00"))).astimezone(USER_TZ)
        midnight = (dt.hour, dt.minute, dt.second) == (0, 0, 0)
        if midnight and (due or len(text) <= 10):
            dt = dt.replace(hour=9)  # a date with no time, same default as arabic_days
        return dt.astimezone(timezone.utc) if due or dt > datetime.now(USER_TZ) else None
    if _is_iso(text):
        # Written out but in the past or over a year away: refused, never handed to the
        # clock words, which read the month and day as an hour.
        return None
    if by_another(text):
        return None
    read, clock = _read_clock(text, waking=waking, every=every)
    if read:
        return clock if clock is not None and clock <= now_utc() + FAR else None
    day = _day_of_month(in_digits(_spaced(text)))
    if day is not None:
        return datetime(day.year, day.month, day.day, 9, tzinfo=USER_TZ).astimezone(timezone.utc)
    said = calendar_date.find(_spaced(text))
    if said is not None and not said.unsure:
        # A date the code read, with no hour it could: nine on that day, and nothing for one
        # that is over, too far, or no day at all.
        if re.search(r"\d", said.rest) or has_explicit_time(said.rest):
            return None
        now = datetime.now(USER_TZ)
        day = calendar_date.coming(said, now.date(), passed=now.hour >= 9)
        if day is None or day > (now + FAR).date():
            return None
        return datetime(day.year, day.month, day.day, 9, tzinfo=USER_TZ).astimezone(timezone.utc)
    if _behind(_spaced(text), datetime.now(USER_TZ)):
        return None
    if due and match_key(text) in _TODAY_KEYS:
        return datetime.now(USER_TZ).replace(hour=9, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
    iso = _parse_with_model(text)
    if not iso and not has_explicit_time(text):
        # Day-only phrases still resolve without a model; a clock time never falls to 9am.
        if _AFTER_TOMORROW.search(_spaced(text)):
            day = datetime.now(USER_TZ) + timedelta(days=2)
            return day.replace(hour=9, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        iso = parse_date_from_text(normalize_user_message(text))
    if not iso:
        return None
    return _aware(datetime.fromisoformat(iso)).astimezone(timezone.utc)


# A day said by itself, in his calendar: its offset from today.
_DAYS = {"today": 0, "اليوم": 0, "النهارده": 0, "tomorrow": 1, "بكرا": 1, "بكره": 1, "غدا": 1,
         "yesterday": -1, "امبارح": -1, "مبارح": -1, "امس": -1, "البارحه": -1}
_TODAY_KEYS = {match_key(w) for w in ("اليوم", "لليوم", "النهارده", "today")}
_IN_DAYS = re.compile(r"^(?:بعد|in)\s+(\d+|يومين|two)\s*(?:ايام|يوم|days?)?$")


def parse_day(text: str, now: Optional[datetime] = None) -> Optional[date]:
    """A day on his calendar from ISO or words («بكرا», «امبارح», «الجمعة الجاية», «بعد يومين»,
    «next Friday»), past ones too, by the code alone: no model is called. None when unread."""
    raw = str(text or "").strip()
    if not raw:
        return None
    now = (now or datetime.now(USER_TZ)).astimezone(USER_TZ)
    today = now.date()
    if _is_iso(raw):
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return dt.astimezone(USER_TZ).date() if dt.tzinfo else dt.date()
    key = match_key(raw)
    days = {match_key(k): v for k, v in _DAYS.items()}
    if key in days:
        return today + timedelta(days=days[key])
    found = _IN_DAYS.match(key)
    if found:
        n = 2 if found[1] in ("يومين", "two") else int(found[1])
        return today + timedelta(days=n)
    if by_another(raw):
        return None
    spaced = _spaced(raw)
    behind = _behind(spaced, now)
    if behind is not None:
        return behind
    if _AFTER_TOMORROW.search(spaced):
        return today + timedelta(days=2)
    ago = _ago(spaced, today)
    if ago is not None:
        return ago
    said = calendar_date.find(spaced)
    if said is not None:
        return calendar_date.nearest(said, today)
    clock = _clock(raw, now)
    if clock is not None:
        return clock.astimezone(USER_TZ).date()
    iso = parse_date_from_text(normalize_user_message(raw))
    return datetime.fromisoformat(iso).date() if iso else None


# «قبل 3 ايام», «من يومين», "3 days ago"; «قبل يومين من العيد» counts from another day.
_SAID_COUNT = {"تلات": 3, "ثلاث": 3, "تلت": 3, "اربع": 4, "خمس": 5, "ست": 6, "سبع": 7, "تمان": 8, "تمن": 8,
               "تسع": 9, "عشر": 10, "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}
_COUNTED = re.compile(rf"(\d{{1,3}}|{'|'.join(_SAID_COUNT)})ة?\s+").pattern
_AGO = re.compile(rf"(?<!\w)(?:قبل|من)\s+(?:{_COUNTED})?([اأ]?يام|يوم|يومين|[اأ]سبوع|[اأ]سبوعين|[اأ]سابيع)(?!\w)(?!\s+من(?!\w))"
                  rf"|\b{_COUNTED}(days?|weeks?)\s+ago\b")


def _ago(t: str, today: date) -> Optional[date]:
    m = _AGO.search(t)
    if not m:
        return None
    count, unit = m[1] or m[3], m[2] or m[4]
    n = 2 if unit.endswith("ين") else 1 if not count else int(count) if count.isdigit() else _SAID_COUNT[count]
    return today - timedelta(days=n * (7 if "سب" in unit or "ساب" in unit or unit.startswith("week") else 1))


def past_day(text: str, now: Optional[datetime] = None) -> Optional[date]:
    """The day something that happened was on, today or before: «مبارح», «الخميس», «قبل 3 ايام», «يوم
    23», «20/12», ISO. None when it is unread, or a day to come."""
    now = (now or datetime.now(USER_TZ)).astimezone(USER_TZ)
    today, t = now.date(), _spaced(text)
    if _is_iso(t.strip()):
        day = parse_day(text, now)
        return day if day and day <= today else None
    behind = _behind(t, now) or _ago(t, today)
    if behind is not None:
        return behind
    said, of_month = calendar_date.find(t), _MONTH_DAY.search(t)
    if said is None and of_month:
        said = calendar_date.Said("", int(of_month[1] or of_month[2]))
    if said is not None:
        return calendar_date.past(said, today)
    weekday = find_day_in_text(t)
    if weekday is not None and not _COMING.search(t):
        return today - timedelta(days=(today.weekday() - weekday) % 7)
    return today if set(t.split()) & _TODAY else None


def day_told(text: str, now: Optional[datetime] = None) -> Optional[date]:
    """The one past day a whole line of his is about («مبارح دفعت خمسين»); None when it names none,
    or another day beside it."""
    now = (now or datetime.now(USER_TZ)).astimezone(USER_TZ)
    t = re.sub(r"(?<!\w)و(?=اليوم|[اأ]?مبارح|[اأ]مس|[اأ]ول\s|بكر|قبل\s)", " ", _spaced(text))
    if _BEFORE_YESTERDAY.search(t) and _YESTERDAY.search(_BEFORE_YESTERDAY.sub(" ", t)):
        return None
    if set(re.sub(r"[^\w\s]", " ", t).split()) & (_TODAY | _TOMORROW):
        return None
    return _behind(t, now) or _ago(t, now.date())


# Where one thing he tells of ends and the next begins: a mark, or «و» before a sum or a day.
_NEXT_THING = re.compile(
    r"(?P<mark>[،؛;\n!؟?]|,(?!\d{3})|\.(?!\d))\s*(?:و(?=\s*[\d\u0621-\u064a]))?"
    r"|(?<!\w)(?:و\s?|and\s)(?=\$?\d|اليوم|النهارد|[اأ]?مبارح|البارح|[اأ]مس|[اأ]ول\s|(?:قبل|من)\s|yesterday|today)")
_SUM = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
# A sum in words («مية وعشرين شيكل») is known by its currency.
_MONEY = re.compile(r"دولار|شي[كق]ل|جنيه|يورو|دينار|ريال|درهم|لير[هة]|\b(?:dollar|shekel|pound|euro)")


def day_of_thing(line: str, words: str, amount: Optional[float] = None,
                 now: Optional[datetime] = None) -> Optional[date]:
    """The past day one of the things ``line`` tells of was on: the one with ``amount`` in it, else
    the one ``words`` are of. A day said before its sum holds for what follows it («مبارح دفعت ٥٠
    عالمطعم و٢٠ تكسي»), one said after a sum is that thing's, and what came before it stays today's
    («٧ دولار سيرفر، ومبارح ١٢٠ مواصلات»). None for today, or when the line does not tell."""
    now = (now or datetime.now(USER_TZ)).astimezone(USER_TZ)
    t, today = _spaced(line), now.date()
    things: List[Dict[str, Any]] = []
    start, joined, holds = 0, False, None
    for cut in [*_NEXT_THING.finditer(t), None]:
        part = t[start:cut.start() if cut else len(t)]
        if part.strip():
            ago = _AGO.search(part)
            sums = [m for m in _SUM.finditer(part) if not (ago and ago.start() <= m.start() < ago.end())]
            is_today = bool(set(re.sub(r"[^\w\s]", " ", part).split()) & _TODAY)
            day = today if is_today else day_told(part, now)
            paid = sums[0] if sums else _MONEY.search(part)
            ahead = part[: paid.start()] if paid else part
            leads = bool(day and (day_told(ahead, now) or set(ahead.split()) & _TODAY))
            if leads:
                holds = day
            things.append({"text": part, "paid": bool(paid), "joined": joined, "day": day or holds,
                           "sums": [float(m[0].replace(",", "")) for m in sums],
                           "last": bool(day) and not leads})
        joined = bool(cut) and not cut["mark"]
        start = cut.end() if cut else len(t)
    # «دفعت ٥٠ عالمطعم و٢٠ تكسي مبارح»: said once at the end, of all that is joined to it.
    if things and things[-1]["last"]:
        for before, after in zip(reversed(things[:-1]), reversed(things)):
            if not after["joined"] or before["day"]:
                break
            before["day"] = after["day"]
    if sum(p["paid"] for p in things) < 2:
        return day_told(line, now)
    said = set(_spaced(words).split())
    of_it = [p for p in things if amount is not None and amount in p["sums"]] or things
    best = max(of_it, key=lambda p: len(said & set(p["text"].split())), default=None)
    if best is None or of_it is things and not said & set(best["text"].split()):
        return None
    return best["day"] if best["day"] != today else None


def parse_bound(text: str, *, end: bool = False) -> Optional[datetime]:
    """``since``/``until``: an ISO date or datetime; a bare date covers its whole day."""
    text = str(text or "").strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if len(text) <= 10 and end:
        dt = dt + timedelta(days=1)
    return _aware(dt).astimezone(timezone.utc)


def period_range(period: str, now: Optional[datetime] = None) -> Tuple[datetime, datetime]:
    """[start, end) in UTC for a named period, in the user's calendar: «هالأسبوع» is from
    Saturday (the week runs Saturday to Friday), «هالشهر» from the 1st, «هالسنة» from January, each up to the end of today;
    «الأسبوع الماضي» and «الشهر الماضي» the whole one before."""
    now = (now or datetime.now(USER_TZ)).astimezone(USER_TZ)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    end = day + timedelta(days=1)
    if period == "yesterday":
        start, end = day - timedelta(days=1), day
    elif period in ("week", "last_week"):
        start = day - timedelta(days=(day.weekday() - 5) % 7)
        if period == "last_week":
            start, end = start - timedelta(days=7), start
    elif period == "month":
        start = day.replace(day=1)
    elif period == "last_month":
        end = day.replace(day=1)
        start = (end - timedelta(days=1)).replace(day=1)
    elif period == "year":
        start = day.replace(month=1, day=1)
    else:
        start = day
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def iso(dt: Optional[datetime]) -> str:
    if not isinstance(dt, datetime):
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)  # Mongo hands back naive UTC
    return dt.astimezone(USER_TZ).replace(microsecond=0).isoformat()

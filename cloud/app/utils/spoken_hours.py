"""The hour as it is said in words («عالخمسة», «العشرة وربع», «سبعة ونص الصبح», "at five"), written
in digits («at 5») before the clock is read (`brain/when`)."""

from __future__ import annotations

import re

_HOURS = {
    1: ("واحدة", "وحدة", "وحده", "one"), 2: ("ثنتين", "تنتين", "two"),
    3: ("ثلاثة", "تلاتة", "تلاته", "ثلاث", "تلات", "three"), 4: ("اربعة", "اربع", "four"),
    5: ("خمسة", "خمس", "five"), 6: ("ستة", "ست", "six"), 7: ("سبعة", "سبع", "seven"),
    8: ("ثمانية", "ثمنية", "تمانية", "تمنية", "ثمان", "تمان", "تمن", "eight"),
    9: ("تسعة", "تسع", "nine"), 10: ("عشرة", "عشر", "ten"),
    11: ("احدعشر", "احداشر", "حداشر", "احدعش", "حدعش", "احداعش", "حداعش", "eleven"),
    12: ("اثنعشر", "اتناشر", "طناشر", "تناشر", "اثنعش", "اتنعش", "تنعش", "طنعش", "اطنعش", "اثناعشر",
         "اثناعش", "اتناعش", "طناعش", "twelve"),
}


def _plain(word: str) -> str:
    return re.sub("[أإآ]", "ا", word).replace("ة", "ه")


_NUMBER = {_plain(w): n for n, words in _HOURS.items() for w in words}


def _any(words) -> str:
    return "|".join(sorted(words, key=len, reverse=True))


_ANY = _any(_NUMBER)
# Said with no «الساعة» or «عال» before it, only the full form is an hour: «خمسة», never «خمس» of
# «خمس حبات», and «وحدة» only as «الوحدة».
_ALONE = _any(w for w, n in _NUMBER.items() if re.search("[ا-ي]", w) and n > 1 and (w.endswith("ه") or n >= 11))
_MARK = re.compile(r"(?:الساعه|ساعه|عند|على|لل|ع)").pattern
# «الساعة اتنين» is two, «عالاتنين» is Monday; «عالست» is six, «للست أم محمد» is not.
_TWO = re.compile(r"(?<!\w)(?:الساعه|ساعه)\s+(?:ال)?(?:اتنين|اثنين)(?!\w)")
_SIX = re.compile(r"^(?!.*ساعه).*ست$")
_LADY = re.compile(r"(?!\s*$|\s+(?:و|الا\s|ال?صبح|ال?مسا|المغرب|الفجر|بالليل|بكر|اليوم|الليله|يوم|كل|ال?\w+\sالجاي))")
_AFTER_MARK = re.compile(rf"(?<!\w){_MARK}\s*(?:ال)?({_ANY})(?!\w)"
                         rf"|(?<!\w)(?:at|half past|quarter past|quarter to)\s+({_ANY})\b")
_BY_ITSELF = re.compile(rf"(?<!\w)(?:ال)?({_ALONE})(?!\w)|(?<!\w)ال(واحده|وحده)(?!\w)")
# «العشرة بدل التسعة»، «مش التسعة»: the hour it is no longer.
_NOT_THIS = re.compile(rf"(?<!\w)(?:بدل|مش|مو|instead of|not)\s+(?:{_MARK}\s*)?(?:ال)?(?:at\s+)?(?:{_ANY}|\d{{1,2}}(?::\d\d)?)(?!\w)")
_MINUTES = {"خمسه": 5, "خمس": 5, "عشره": 10, "عشر": 10, "عشرين": 20, "5": 5, "10": 10, "20": 20, "25": 25}
_AND_MINUTES = re.compile(
    r"(?<=\d) و(خمسه|خمس|عشره|عشر|عشرين|5|10|20|25)(?:\s(?:دقايق|دقيقه|دقائق))?(?!\w)"
    r"|(?<=\d) الا (خمسه|خمس|عشره|عشر|5|10)(?:\s(?:دقايق|دقيقه|دقائق))?(?!\w)")
# «ونص وخمسة»، «ونص الا خمسة».
_HALF_AND = re.compile(r"(?<=\d) ونص (و\s?|الا )(?:خمسه|خمس|5)(?:\s(?:دقايق|دقائق))?(?!\w)")
_COUNTED = re.compile(r"\s(?:دقيق|دقايق|دقائق|ساع|يوم|ايام|اسبوع|اسابيع|شهر|شهور|اشهر|سن[هي]|مر[هات]|"
                      r"minutes?|hours?|days?|weeks?|months?|times?)")


def in_digits(text: str) -> str:
    """``text`` with the hour it says in words written as "at 5", its spoken minutes as 5:10.
    A count («خمس دقايق») stays as it is said."""
    t = _NOT_THIS.sub(" ", _plain(text))

    def hour(m: re.Match) -> str:
        word = next(g for g in m.groups() if g)
        if _COUNTED.match(t, m.end()) or (_SIX.search(m[0]) and _LADY.match(t, m.end())):
            return m[0]
        lead = m[0][:-len(word)] if re.search(r"past|to\s", m[0]) else "at "
        return f"{lead}{_NUMBER[word]}"

    t = _AFTER_MARK.sub(hour, _TWO.sub("at 2", t))
    if not re.search(r"\d", t):
        found = next((m for m in _BY_ITSELF.finditer(t)
                      if not re.search(r"(?:بعد|كل|قبل)\s$", t[:m.start()]) and not _COUNTED.match(t, m.end())), None)
        if found:
            t = f"{t[:found.start()]}at {_NUMBER[found[1] or found[2]]}{t[found.end():]}"
    return _minutes_said(t)


def _minutes_said(t: str) -> str:
    """«5 وعشرة», «6 الا خمس دقايق», «5 ونص وخمسة» as 5:10, 5:55, 5:35."""
    m = _HALF_AND.search(t)
    minutes = (35 if m[1].startswith("و") else 25) if m else None
    if m is None:
        m = _AND_MINUTES.search(t)
        minutes = _MINUTES[m[1]] if m and m[1] else -_MINUTES[m[2]] if m else None
    if m is None:
        return t
    at = re.search(r"(\d{1,2})$", t[:m.start()])
    if at is None or not 0 <= int(at[1]) <= 23:
        return t
    hour = int(at[1]) if minutes > 0 else (int(at[1]) - 1) or 12
    return f"{t[:at.start()]}{hour}:{minutes % 60:02d}{t[m.end():]}"

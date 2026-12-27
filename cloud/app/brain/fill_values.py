"""What a fill may write and pick: only what he said (`features/browser_job`).

His values are read from his own words by code, never from the model's (`his_values`: his
messages of the conversation, and his name from his profile, which she never asks him for):
what follows a field's name («الاسم: نبيل», «phone 0599…»), his words in a row as he talks
(«باسم عمر خالد», `fill_spoken`: never a command, a field's name or a choice among them), an e-mail address, a phone
number, a date (`_days`: «PickUp Date 2026-12-20», 7 Dec 2026, was refused as not his and
always asked; «بعد بكرا» is one too), a number in figures or in words («لأربعة»), and each word of his that is not a command («حطي»، «fill», «the form»).

Before any value is typed (`vet_type`), any box ticked or option picked (`vet_choose`), it is
checked against them: as he said it (a phone by its digits), never one that only looks like
it («Nabeel» for «نبيل», «Extra Large» for «large»); never a choice of his typed into a text
field («نبيل لارج», 4 Nov 2026: the size went into the name); never a value of one kind in a
field of another (an e-mail in the name). A choice may be named in the other script: «لارج»
picks «Large», by the letters both are said with (`_skeleton`). An option of several words is
his when he said each word that sets it apart from the field's other options («morning» picks
«Morning session»), or every word of it when it is alone (a box to agree to terms stays empty
until he says those words). A time is his as he said it («3 pm», «الساعة 3 العصر») and is
written as a time field takes it (`time_of`, HH:MM); a number of his («2 people») picks the
option «2». What is refused is asked of him (`asked`), and the question before sending shows
what will be sent (`summary`).
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Dict, Iterable, List, Optional, Set

from app.brain import fill_spoken, lang, when
from app.utils.nlp_normalizer import LATIN_DIGITS

NOT_HIS, A_CHOICE, WRONG_FIELD = "not_his", "a_choice", "wrong_field"
NAME, EMAIL, PHONE, DATE, TIME, NUMBER, TEXT = "name", "email", "phone", "date", "time", "number", "text"

# A choice's options said to him when none is what he said, at most.
OPTIONS_SAID = 8

_URL = re.compile(r"https?://\S+|www\.\S+", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_PHONE = re.compile(r"\+?\d[\d\s\-()]{5,}\d")
# A day as he writes it: year first (2026-12-20), or the day and month before the year (20/12/2026).
_DATE = re.compile(r"(?<!\d)(?:(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})|(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}))(?!\d)")
# A time as he says it: «15:00», «3 pm», «3:30م», «الساعة 3 العصر», «at 3». A bare number is no
# time («3 people»): it needs its minutes, its half of the day, or «at» / «الساعة» before it.
_TIME = re.compile(
    r"(?:(?P<at>\bat|الساعة|الساعه|ساعة|ساعه)\s*)?(?<![\d:/.\-])(?P<h>\d{1,2})(?::(?P<m>[0-5]\d))?(?![\d/.\-]|:\d)"
    r"(?:\s*(?P<half>a\.?m\.?|p\.?m\.?|صباحا|الصبح|الصباح|صباح|مساء|المساء|مسا|العصر|عصرا|الظهر|الضهر|ظهرا|ضهرا|بالليل|الليل|ليلا|ص|م)"
    r"(?!\w))?", re.I)
_NUMBER = re.compile(r"(?<![\d:/.\-])\d{1,4}(?![\d:/.\-])")
_CLAUSES = re.compile(r"[،,;\n؛]+")
_PAIR = re.compile(r"^\s*([^:：=]{1,30}?)\s*[:：=]\s*(.+?)\s*$")
_KEY = re.compile(
    r"(?:^|\s)(الاسم|اسم|الهاتف|هاتف|الجوال|جوال|الموبايل|موبايل|الرقم|رقم|الإيميل|الايميل|إيميل|ايميل|البريد|"
    r"الحجم|حجم|ملاحظات|name|e-?mail|phone|tel|telephone|mobile|number|size|notes?|comments?)\s+(.+)$", re.I)
_PARTS = re.compile(r"\s+(?:and|with|&|مع)\s+|\s+و(?=\S)", re.I)
# His words that ask, not values.
_FILLER = frozenset("""
حطي حط حطيلي عبي عبيلي عبيها املي امليلي اكتبي اكتب سجليني سجلي اعملي بدي بدك ابغى اريد لو سمحت من فضلك
النموذج نموذج الفورم فورم الصفحه صفحه على في ب من مع و او هاد هاي هالنموذج فيه فيها الي اللي اسمي باسمي
fill in out it the a an form page this that with my me please for on of to and or put enter use type sign up
""".split())
# What asks her to fill, and what a field is called: never at either end of his words in a row.
_COMMANDS = frozenset("""
حطي حط حطيلي عبي عبيلي عبيها عبيه املي امليلي اكتبي اكتب اكتبيلي سجليني سجلي سجليلي اعملي احجزي احجزيلي احجز
النموذج نموذج الفورم فورم الصفحه صفحه هالنموذج باسم باسمي اسمي ورقمي رقمي ايميلي وايميلي الاسم اسم ورقم
fill form page enter type sign put book name email phone number
""".split())
_FIELD_KINDS = ((EMAIL, re.compile(r"e-?mail|بريد|إيميل|ايميل", re.I)),
                (PHONE, re.compile(r"phone|\btel\b|mobile|هاتف|جوال|موبايل|رقم", re.I)),
                (DATE, re.compile(r"\bdate\b|تاريخ", re.I)),
                (NAME, re.compile(r"name|اسم", re.I)))
_TASHKEEL = re.compile(r"[ً-ْـ]")


def _norm(text: Any) -> str:
    s = _TASHKEEL.sub("", str(text or "")).lower()
    s = s.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا").replace("ى", "ي").replace("ة", "ه")
    return re.sub(r"\s+", " ", s).strip(" .،,؛;:!?؟\"'«»()")


# The letters a word is said with, in either script: «لارج» and «Large» are «lrj».
_AR = {"ب": "b", "ت": "t", "ث": "t", "ج": "j", "ح": "h", "خ": "kh", "د": "d", "ذ": "z", "ر": "r", "ز": "z",
       "س": "s", "ش": "sh", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "", "غ": "gh", "ف": "f", "ق": "k",
       "ك": "k", "ل": "l", "م": "m", "ن": "n", "ه": "h", "ة": "h", "ء": "", "ئ": "", "ؤ": "", "پ": "b",
       "چ": "sh", "ڤ": "v", "گ": "j"}
_LATIN = {"c": "k", "q": "k", "g": "j", "x": "ks", "p": "b", "v": "f", "w": "", "y": ""}


def _skeleton(text: str) -> str:
    """Word by word: «Morning yoga» is two words, never «morning» said with one more letter."""
    words = []
    for word in _norm(text).split():
        out = []
        for ch in word:
            if ch in _AR:
                out.append(_AR[ch])
            elif "a" <= ch <= "z":
                out.append("" if ch in "aeiou" else _LATIN.get(ch, ch))
            elif ch.isdigit():
                out.append(str(int(ch)))       # «2:00 PM» is not «3:00 PM», nor «pm» alone
        s = re.sub(r"(.)\1+", r"\1", "".join(out).replace("ch", "sh").replace("ck", "k"))
        if s:
            words.append(s)
    return " ".join(words)


def _days(text: str, whole: bool = False) -> Set[str]:
    """The days ``text`` names (all of it with ``whole``), as YYYY-MM-DD: both readings of a day
    and month that could be either (05/06/2026), none that is no day."""
    found = [_DATE.fullmatch(text.strip())] if whole else list(_DATE.finditer(text))
    out: Set[str] = set()
    for m in filter(None, found):
        if m.group(1):
            readings = [(m.group(1), m.group(2), m.group(3))]
        else:
            readings = [(m.group(6), m.group(5), m.group(4)), (m.group(6), m.group(4), m.group(5))]
        for y, mo, d in readings:
            try:
                out.add(date(int(y), int(mo), int(d)).isoformat())
            except ValueError:
                continue
    if whole and not out:
        out.update(filter(None, [fill_spoken.day(text)]))
    return out


def _times(text: str, whole: bool = False) -> Set[str]:
    """The times ``text`` names (all of it with ``whole``), as HH:MM: both halves of the day for
    an hour he gave without one («الساعة 3» is 03:00 or 15:00), none that is no time."""
    text = _TASHKEEL.sub("", text)
    found = [_TIME.fullmatch(text.strip())] if whole else list(_TIME.finditer(text))
    out: Set[str] = set()
    for m in filter(None, found):
        if not (m.group("at") or m.group("m") or m.group("half")):
            continue
        hour, minute = int(m.group("h")), int(m.group("m") or 0)
        half = (m.group("half") or "").lower()
        if hour > 23 or (half and not 1 <= hour <= 12):
            continue
        if half:
            hours = {when.on_the_clock(hour, half.replace(".", ""))}
        else:
            hours = {hour} if hour > 12 or hour == 0 else {hour % 12, hour % 12 + 12}
        out.update(f"{h:02d}:{minute:02d}" for h in hours)
    return out


def time_of(text: str) -> Optional[str]:
    """The one time ``text`` names, as a time field takes it (HH:MM); None when it is not one
    time for sure."""
    times = _times(text, whole=True)
    return times.pop() if len(times) == 1 else None


def day_of(text: str) -> Optional[str]:
    """The one day ``text`` names, as a date field takes it (YYYY-MM-DD); None when it is not one
    day for sure."""
    days = _days(text, whole=True)
    return days.pop() if len(days) == 1 else None


def _kind_of_value(text: str, key: str = "") -> str:
    if _EMAIL.fullmatch(text.strip()):
        return EMAIL
    if _days(text, whole=True):
        return DATE
    if _times(text, whole=True):
        return TIME
    if _PHONE.fullmatch(text.strip()) and sum(c.isdigit() for c in text) >= 7:
        return PHONE
    for kind, words in _FIELD_KINDS:
        if key and words.search(key):
            return kind
    return TEXT


def _value(text: str, kind: str) -> Dict[str, str]:
    norm = re.sub(r"\D", "", text) if kind == PHONE else "|".join(sorted(_days(text))) if kind == DATE \
        else "|".join(sorted(_times(text))) if kind == TIME else str(int(text)) if kind == NUMBER else _norm(text)
    return {"text": text.strip(), "kind": kind, "norm": norm}


def his_values(said: Iterable[str], preferred_name: str = "") -> List[Dict[str, str]]:
    """The values in his own words (his messages), and his name from his profile."""
    out: List[Dict[str, str]] = []

    def add(text: str, kind: str) -> None:
        text = text.strip()
        if text and not any(v["text"] == text and v["kind"] == kind for v in out):
            out.append(_value(text, kind))

    if preferred_name:
        add(preferred_name, NAME)             # she has it: never asked for
    for message in said:
        words = _URL.sub(" ", str(message or "").translate(LATIN_DIGITS))
        for m in _EMAIL.finditer(words):
            add(m.group(0), EMAIL)
        for m in _DATE.finditer(words):
            if _days(m.group(0)):
                add(m.group(0), DATE)
        rest = _DATE.sub(" ", _EMAIL.sub(" ", words))
        for m in _PHONE.finditer(rest):
            if sum(c.isdigit() for c in m.group(0)) >= 7:
                add(m.group(0), PHONE)
                rest = rest.replace(m.group(0), " ")
        named, rest = fill_spoken.days(fill_spoken.in_figures(_norm(rest)))
        out += [{"text": said, "kind": DATE, "norm": day} for said, day in named]
        for m in _TIME.finditer(rest):
            if _times(m.group(0)):
                add(m.group(0), TIME)
                rest = rest.replace(m.group(0), " ", 1)
        for m in _NUMBER.finditer(rest):
            add(m.group(0), NUMBER)
        for clause in _CLAUSES.split(words):
            pair = _PAIR.match(clause) or _KEY.search(clause)
            if pair:
                key, value = pair.group(1), pair.group(2)
                add(value, _kind_of_value(value, key))
                for part in _PARTS.split(value):
                    add(part, _kind_of_value(part, key))
            for token in re.split(r"[\s:：=]+", clause):
                word = token.strip(" .،,؛;:!?؟\"'«»()")
                if _norm(word).startswith("و") and len(word) > 3 and _norm(word[1:]) not in _FILLER:
                    word = word[1:]             # «ولارج»: «و» is «and»
                if len(word) >= 2 and _norm(word) not in _FILLER and not _EMAIL.search(word) \
                        and not any(c.isdigit() for c in word):
                    add(word, TEXT)
        for apart in (_EMAIL, _DATE, _PHONE):
            words = apart.sub(f" {fill_spoken.APART} ", words)
        out.append({"text": "", "kind": fill_spoken.RUN, "norm": _norm(fill_spoken.words(words))})
    return out


def _in_his_words(values: List[Dict[str, str]], text: str, field: Dict[str, Any]) -> Optional[str]:
    """Why ``text``, no value of his by itself, is not his own words in a row either (None when
    it is): only for a name or a text, and never with a command, a field's name or a choice."""
    kind, run = _field_kind(field), _norm(fill_spoken.words(text)).split()
    if kind not in (TEXT, NAME) or not run or fill_spoken.APART in run or not fill_spoken.follows(" ".join(run), values):
        return NOT_HIS
    ends = {run[0], run[-1]}
    if ends & _COMMANDS or all(w in _FILLER or w.isdigit() for w in run):
        return NOT_HIS
    if kind == NAME and (len(run) > 4 or any(w in _FILLER or w in _COMMANDS or w.isdigit() for w in run)):
        return NOT_HIS
    if any(_same(w, c) for w in run for c in field.get("choices") or []):
        return A_CHOICE
    return None


def _field_kind(field: Dict[str, Any]) -> str:
    kind = str(field.get("type") or "").lower()
    if kind == "email":
        return EMAIL
    if kind == "tel":
        return PHONE
    if kind == "date":
        return DATE
    if kind == "time":
        return TIME
    words = " ".join(str(field.get(k) or "") for k in ("label", "name", "id", "autocomplete"))
    for found, pattern in _FIELD_KINDS:
        if pattern.search(words):
            return found
    return TEXT


def _same(a: str, b: str) -> bool:
    """One choice: the same words, the same letters in the other script, or the same time."""
    if _norm(a) == _norm(b):
        return True
    ta = _times(a, whole=True)
    if len(ta) == 1 and ta == _times(b, whole=True):
        return True
    sa, sb = _skeleton(a), _skeleton(b)
    return len(sa) >= 2 and sa == sb


def vet_type(values: List[Dict[str, str]], text: str, field: Dict[str, Any]) -> Optional[str]:
    """Why ``text`` may not be typed into ``field`` (None when it may)."""
    if not _norm(text):
        return None                       # clearing a field writes nothing of anyone's
    digits, days, times = re.sub(r"\D", "", text), _days(text, whole=True), _times(text, whole=True)
    matches = [v for v in values if (v["norm"] == digits if v["kind"] == PHONE else
                                     bool(days & set(v["norm"].split("|"))) if v["kind"] == DATE else
                                     bool(times & set(v["norm"].split("|"))) if v["kind"] == TIME else
                                     v["norm"] == _norm(text) and v["kind"] != fill_spoken.RUN)]
    if not matches:
        return _in_his_words(values, text, field)
    kind = _field_kind(field)
    if kind in (TEXT, NAME) and any(_same(text, c) for c in field.get("choices") or []):
        return A_CHOICE
    kinds = {v["kind"] for v in matches}
    if kind in (EMAIL, PHONE, DATE, TIME) and kind not in kinds:
        return WRONG_FIELD
    if kind in (TEXT, NAME) and kinds <= {EMAIL, PHONE, DATE}:
        return WRONG_FIELD
    if kind == NAME and kinds <= {EMAIL, PHONE, DATE, TIME, NUMBER}:
        return WRONG_FIELD                # «3 pm» or «2» is no name
    return None


def _bare(word: str) -> str:
    return word[2:] if word.startswith("ال") and len(word) > 4 else word


def _tokens(label: str) -> Set[str]:
    """What an option says, each a thing he must have said: its words (never a filler word), its
    numbers, and each time it names (``@`` and its readings)."""
    text = _TASHKEEL.sub("", label)
    out = {"@" + "|".join(sorted(_times(m.group(0)))) for m in _TIME.finditer(text) if _times(m.group(0))}
    text = _TIME.sub(lambda m: " " if _times(m.group(0)) else m.group(0), text)
    for word in re.split(r"[\s/\-\u2013\u2014()\[\],،؛;:|&+]+", text):
        word = _norm(word)
        if word.isdigit():
            out.add(str(int(word)))
        elif len(word) >= 2 and word not in _FILLER:
            out.add(_bare(word))
    return out


def _said(values: List[Dict[str, str]], token: str) -> bool:
    if token.startswith("@"):
        return any(v["kind"] == TIME and set(token[1:].split("|")) & set(v["norm"].split("|")) for v in values)
    if token.isdigit():
        return any(v["kind"] == NUMBER and v["norm"] == token for v in values)
    return any(v["kind"] == TEXT and (_same(v["text"], token) or _same(_bare(v["norm"]), token)) for v in values)


def vet_choose(values: List[Dict[str, str]], label: str, checked: bool,
               options: Iterable[str] = ()) -> Optional[str]:
    """Why the option ``label`` may not be ticked or picked (None when it may): he said it, or
    each thing it says; or, among the field's ``options``, what he said sets it apart and
    sets no other apart. Unticking takes nothing of his."""
    if checked:
        return None
    if any(v["kind"] == TEXT and _same(v["text"], label) for v in values):
        return None
    own = _tokens(label)
    if own and all(_said(values, t) for t in own):
        return None
    every = [_tokens(o) for o in options]
    if len(every) < 2 or own not in every:
        return NOT_HIS
    common = set.intersection(*every)
    said = {t for tokens in every for t in tokens - common if _said(values, t)}
    alone = not any(said <= tokens for tokens in every if tokens != own)
    return None if said and said <= own and alone else NOT_HIS


def summary(fields: List[Dict[str, Any]], names: Optional[Dict[str, str]] = None) -> str:
    """What the form sends, a field a line: its name and its value, a required empty one said so
    and an optional empty one left out. A field's name and an option picked are said by
    ``names`` (`fill_meaning.names`, his language); a value he gave is said as he gave it."""
    names, shown = names or {}, []
    for f in fields:
        value, name = str(f.get("value") or "").strip(), str(f.get("field") or "؟")
        if value and f.get("options"):
            value = lang.say("sep").join(names.get(o, o) for o in f["options"])
        if value or f.get("required"):
            shown.append(f"• {names.get(name, name)}: {value or lang.say('fill_empty_required')}")
    return "\n".join(shown)


def said_of(fields: Iterable[Dict[str, Any]]) -> List[str]:
    """The page's own words `summary` shows: the names of the fields it shows and the options picked."""
    shown = [f for f in fields if str(f.get("value") or "").strip() or f.get("required")]
    return [w for f in shown for w in (str(f.get("field") or ""), *(f.get("options") or []))]


def required_empty(fields: List[Dict[str, Any]]) -> List[str]:
    """The names of the fields the form requires that are still empty."""
    return [str(f.get("field") or "؟") for f in fields if f.get("required") and not str(f.get("value") or "").strip()]


def asked(refused: List[Dict[str, Any]], names: Optional[Dict[str, str]] = None) -> str:
    """What she did not write, asked of him: the fields he gave nothing for in one line, and each
    choice none of whose options is what he said, with its options."""
    names, plain, lines = names or {}, [], []
    for r in {str(r.get("field") or "؟"): r for r in refused}.values():
        name = names.get(str(r.get("field")), str(r.get("field") or "؟"))
        if r.get("options"):
            lines.append(lang.say("fill_asked_option", field=name, options=lang.say("sep").join(
                names.get(o, o) for o in r["options"][:OPTIONS_SAID])))
        else:
            plain.append(f"«{name}»")
    if plain:
        lines.insert(0, lang.say("fill_asked", fields=lang.say("sep").join(plain)))
    return "\n".join(lines)

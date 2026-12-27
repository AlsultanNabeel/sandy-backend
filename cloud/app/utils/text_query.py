"""Case-insensitive text match fragments for Mongo queries.

User text is ``re.escape``d so it can't act as a pattern (``.*``, ReDoS).
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List

# Letters written more than one way, and the marks he may leave out.
_SPELLINGS = ("اأإآٱ", "وؤ", "يىئ", "هة")
_MARKS = f"[{''.join(map(chr, (*range(0x64B, 0x653), 0x640)))}]*"
# «بالبحر»، «للسيارة»، «سيارات»: what is written onto a word, before it and after it.
_BEFORE = re.compile(r"^(?:[وبلفك]?ال|لل)(?=\w{2})")
_AFTER = re.compile(r"(?<=\w{2})(?:ات|[ةه])$")


def contains(field: str, text: str) -> Dict[str, Any]:
    """Documents whose `field` contains `text`, ignoring case and how an Arabic letter is written."""
    said = re.sub(_MARKS, "", str(text or "").strip())
    return {field: {"$regex": "".join(_letter(c) + (_MARKS if "ء" <= c <= "ي" else "") for c in said),
                    "$options": "i"}}


# What a search result shows of a line, and how much of it comes before the words found: the app
# shows one line, so they are near its start.
EXCERPT = 120
_BEFORE_IT = 20


def excerpt(line: str, hit: "re.Pattern[str]") -> str:
    """The part of ``line`` where ``hit`` is, from a word's start; its beginning when that is near."""
    found = hit.search(line)
    if found is None or found.start() <= _BEFORE_IT:
        return line[:EXCERPT]
    space = line.rfind(" ", 0, found.start() - _BEFORE_IT)
    return ("…" + line[space + 1:])[:EXCERPT]


def _letter(ch: str) -> str:
    return next((f"[{same}]" for same in _SPELLINGS if ch in same), re.escape(ch))


def _as_written(word: str) -> str:
    """A pattern of the word however it is spelled, with «ال» or without it."""
    word = _AFTER.sub("", _BEFORE.sub("", re.sub(_MARKS, "", word)))
    return _MARKS.join(_letter(ch) for ch in word)


def each_word(fields: Iterable[str], text: str, *, unsaid: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """A condition for each word of ``text``: that it is in one of ``fields``. ``unsaid`` are the
    words that name what is looked for («صورة»), and say nothing of which one."""
    of_no_use = {_as_written(w) for w in unsaid}
    asked = [w for w in re.findall(rf"(?:\w|{_MARKS[:-1]})+", str(text or "").lower())]
    patterns = [p for w in asked for p in [_as_written(w)] if p and not {p, _as_written(w[1:])} & of_no_use]
    return [{"$or": [{f: {"$regex": p, "$options": "i"}} for f in fields]} for p in patterns]

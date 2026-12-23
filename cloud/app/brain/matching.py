"""Find one row by what the user called it ("delete the gym task").

Exact, then its whole words contained, then a guess (part of a word, or fuzzy >= 0.72), on a normaliser that folds Arabic
letter variants, diacritics, digits and a leading «ال», applied to any block row
that has ``text``.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Dict, List

from app.utils.nlp_normalizer import LATIN_DIGITS

FUZZY = 0.72

# Words that name the row's type rather than the row ("delete the task gym").
_FILLER = {"مهمه", "المهمه", "تاسك", "task"}


def match_key(value: str) -> str:
    text = str(value or "").strip().lower()
    text = text.translate(LATIN_DIGITS)
    text = re.sub(r"[ًٌٍَُِّْـ]", "", text)
    for a, b in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ٱ", "ا"),
                 ("ؤ", "و"), ("ئ", "ي"), ("ى", "ي"), ("ة", "ه")):
        text = text.replace(a, b)
    text = re.sub(r"[^\w؀-ۿ]+", " ", text)
    tokens = []
    for token in text.split():
        if token in _FILLER:
            continue
        if token.startswith("ال") and len(token) > 3:
            token = token[2:]
        tokens.append(token)
    return " ".join(tokens)


def match_score(a: str, b: str) -> float:
    return SequenceMatcher(None, match_key(a), match_key(b)).ratio()


def _same(word: str, want: str) -> bool:
    """Whether a row's word is the said one, whatever is written onto it («كتابي», "cars")."""
    if word == want or len(want) < 3:
        return word == want
    if word.isascii():
        return word.removesuffix("s") == want.removesuffix("s")
    front, _, mine = word.rpartition(want)
    # «وخبز», «بالجيم», «عالجيم», «للسيارة»; «كتابي».
    return mine in ("", "ي") and want in word and re.fullmatch("[وف]?[بلعهك]?(ال|ل)?", front) is not None


def _holds(row: List[str], said: List[str]) -> bool:
    """Whether the row's words hold the said ones, whole and in order."""
    n = len(said)
    return any(all(map(_same, row[i:i + n], said)) for i in range(len(row) - n + 1))


def match_rows(reference: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """``{"status": matched|ambiguous|not_found|missing, "row", "matches", "tier"}``;
    ``tier`` says how: exact, contained, or fuzzy (a guess, never acted on: the tool names it and the model asks)."""
    ref = match_key(reference)
    if not ref:
        return {"status": "missing", "row": None, "matches": []}
    ladder = (
        ("exact", lambda r: match_key(r.get("text", "")) == ref),
        ("contained", lambda r: _holds(match_key(r.get("text", "")).split(), ref.split())),
        # Part of a word («تمر» in «تمرين», "car" in "card") is a guess like a near spelling.
        ("fuzzy", lambda r: ref in match_key(r.get("text", "")) or match_score(ref, r.get("text", "")) >= FUZZY),
    )
    for tier, test in ladder:
        hits = [r for r in rows if test(r)]
        if len(hits) == 1:
            return {"status": "matched", "row": hits[0], "matches": hits, "tier": tier}
        if hits:
            return {"status": "ambiguous", "row": None, "matches": hits, "tier": tier}
    return {"status": "not_found", "row": None, "matches": []}

"""The services he can connect with one tap (`connections_list.json`), and finding one in them.

The list is ours: a service is added by a line in the file, after its address and its sign-in
were checked against its own documents, and nothing a service says of itself ever enters it. Each:

  {key, group, url, name {ar, en}, line {ar, en}, words, scopes?, through?}

``line`` is what she can do with it, in one line; ``words`` what else he may call it or what it is
for, to find it by; ``through`` the places it reaches, which he names instead of it (انستغرام
through بفر). One with an entry in `connections.CATALOGUE` has its address there and none here.
The list is never in a prompt: `find` reads it when a request may need it.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Tuple

from app.brain import lang

_FILE = Path(__file__).with_name("connections_list.json")
FOUND_MAX = 6
_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ـ": "", **dict.fromkeys(map(chr, range(0x64B, 0x653)), "")})
_WORD = re.compile(r"\w+")


@lru_cache(maxsize=1)
def _read() -> Dict[str, Any]:
    return json.loads(_FILE.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def by_key() -> Dict[str, Dict[str, Any]]:
    return {s["key"]: s for s in _read()["services"]}


def _said(both: Dict[str, str]) -> str:
    return both[lang.AR if lang.current() == lang.AR else "en"]


def name(key: str) -> str:
    return _said(by_key()[key]["name"])


def line(key: str) -> str:
    return _said(by_key()[key]["line"])


def scopes(key: str) -> Tuple[str, ...]:
    """What we ask of it, when that is less than all it offers."""
    return tuple(by_key().get(key, {}).get("scopes") or ())


def names(key: str) -> List[str]:
    """What he may call it, in either language, and the places he reaches by it."""
    return [n.lower() for n in by_key()[key]["name"].values()] + list(by_key()[key].get("through") or ())


def groups() -> List[Dict[str, Any]]:
    """The groups in their order, each {key, name, services: keys}."""
    return [{"key": g["key"], "name": _said(g["name"]),
             "services": [s["key"] for s in _read()["services"] if s["group"] == g["key"]]}
            for g in _read()["groups"]]


def _words(text: str) -> List[str]:
    """Its words as they are compared: one spelling, «ال» and a letter written onto it dropped."""
    out = []
    for word in _WORD.findall(str(text or "").lower().translate(_FOLD)):
        bare = re.sub(r"^[وبلفع]?ال(?=\w{3})", "", word)
        out.append(bare)
    return [w for w in out if len(w) > 1]


def _forms(word: str) -> List[str]:
    """A word he said, and it without a letter before it or «ي، ك، نا» after it (بنوشن، ملاحظاتي)."""
    heads = [word, *([word[1:]] if re.match(r"[وبلف]\w{3}", word) else [])]
    return [*heads, *(re.sub(r"(?<=\w{3})(?:ي|ك|نا)$", "", h) for h in heads)]


def _bare(text: str) -> str:
    """A name as it is compared: one word, and an Arabic one without its long vowels (جيت هب، جيت هاب)
    when enough of it is left to be no other word."""
    whole = "".join(_words(text))
    short = whole[:1] + re.sub("[اوي]", "", whole[1:])
    return short if len(short) > 3 else whole


def named(text: str, *, through: bool = True) -> List[str]:
    """The services a text calls by name, however he spells it; without ``through`` only by the
    service's own name."""
    said = _words(text)
    spoken = {_bare("".join([form, *said[at + 1:at + size]]))
              for at in range(len(said)) for size in (1, 2, 3) for form in _forms(said[at])}
    return [key for key in by_key() if any(_bare(n) in spoken for n in names(key)[:None if through else 2])]


@lru_cache(maxsize=1)
def _index() -> Dict[str, Dict[str, int]]:
    """Each service's words and how much finding it by one says: its name most, its group least."""
    group = {g["key"]: " ".join(g["name"].values()) for g in _read()["groups"]}
    out: Dict[str, Dict[str, int]] = {}
    for key, s in by_key().items():
        mine: Dict[str, int] = {}
        for text, weight in ((group[s["group"]], 1), (s["words"], 3),
                             (" ".join(s["name"].values()) + " " + key, 8)):
            mine.update({w: weight for w in _words(text)})
        out[key] = mine
    return out


def find(query: str) -> List[str]:
    """The services a request may need, best first, `FOUND_MAX` at most."""
    asked = [_forms(w) for w in set(_words(query))]
    scored = [(sum(max(mine.get(f, 0) for f in forms) for forms in asked), key) for key, mine in _index().items()]
    best = max((score for score, _ in scored), default=0)
    kept = [(score, key) for score, key in scored if score and score * 3 >= best]
    return [key for _, key in sorted(kept, key=lambda found: -found[0])][:FOUND_MAX]

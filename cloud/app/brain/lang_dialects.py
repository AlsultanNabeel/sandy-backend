"""The server's own Arabic sentences in the user's dialect.

`lang.PHRASES` holds each sentence in Palestinian, the default. A dialect's file
(`dialects/<key>.json`) holds only what it says otherwise: its ``phrases`` by the same key, the
``months`` and ``parts_of_day`` it names, and the words it counts (``counted``). What a file does
not hold is said as it stands. What a model reads of a tool (``voice_…`` notes) and a line of
safety (`refusals`) is not in them. `tests/test_dialect_sentences.py` holds every file to the
same keys and slots.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

_FILES = Path(__file__).with_name("dialects")


@lru_cache(maxsize=None)
def words(dialect: str) -> Dict[str, Any]:
    """The dialect's own words, empty for the default and for one with no file."""
    path = _FILES / f"{dialect}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def phrase(dialect: str, key: str) -> Optional[str]:
    return words(dialect).get("phrases", {}).get(key)


def listed(dialect: str, name: str, default: Sequence[str]) -> Sequence[str]:
    """``months`` or ``parts_of_day`` as the dialect names them, else ``default``."""
    return words(dialect).get(name, default)


def counted(dialect: str, word: str) -> Optional[Sequence[str]]:
    """One, two, a few and many of ``word`` in the dialect."""
    return words(dialect).get("counted", {}).get(word)

"""Case-insensitive text match fragments for Mongo queries.

User text is ``re.escape``d so it can't act as a pattern (``.*``, ReDoS).
"""

from __future__ import annotations

import re
from typing import Any, Dict


# One Arabic letter as people write it: «إجازة», «اجازة» and «اجازه» are the same word.
_SAME = [("اأإآٱ", "[اأإآٱ]"), ("ةه", "[ةه]"), ("ىيئ", "[ىيئ]"), ("وؤ", "[وؤ]")]
_LETTER = {c: group for letters, group in _SAME for c in letters}
# The marks over letters, there or not: «مُهمّة» is found by «مهمة».
_MARKS = "[\u064b-\u0652\u0640]*"


def contains(field: str, text: str) -> Dict[str, Any]:
    """Documents whose `field` contains `text`, ignoring case and how an Arabic letter is written."""
    said = re.sub(_MARKS, "", str(text or "").strip())
    pattern = "".join((_LETTER.get(c) or re.escape(c)) + (_MARKS if "\u0621" <= c <= "\u064a" else "") for c in said)
    return {field: {"$regex": pattern, "$options": "i"}}

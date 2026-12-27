"""A word is found however its letters are written (`utils/text_query`)."""
from __future__ import annotations

import re

import pytest

from app.utils.text_query import contains


def _finds(q, text):
    m = contains("text", q)["text"]
    return bool(re.search(m["$regex"], text, re.IGNORECASE))


@pytest.mark.parametrize("q", ["إجازة", "اجازة", "أجازة", "اجازه", "الاجازة"])
def test_a_hamza_or_a_ta_written_another_way_is_the_same_word(q):
    assert _finds(q, "بدي أحكي عن الإجازة") and _finds(q, "بدي احكي عن الاجازه")


def test_marks_and_the_other_letters():
    assert _finds("مهمة", "عندي مُهمّة") and _finds("اسماء", "أسماء") and _finds("مستشفي", "المستشفى") and _finds("مسؤول", "مسوول")


def test_a_pattern_is_still_only_words():
    assert not _finds(".*", "كلام") and _finds("a+b", "A+B") and not _finds("إجازة", "جواز")

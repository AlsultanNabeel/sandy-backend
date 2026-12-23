"""Listening mode ends on an exit phrase said alone (`voice_ws/listen.is_exit`), in Arabic and
English alike; a sentence that only contains one goes on being written down."""
from __future__ import annotations

import pytest

from app.api.voice_ws.listen import is_exit


@pytest.mark.parametrize("said", [
    "خلصت", "خلصنا", "خلص يا ساندي", "ساندي خلص", "طيب خلص يا ساندي", "خلصنا.", "خَلَصْت!", "ساندي خلصنا", "ساندي، خلصنا", "خلصنا يا ساندي",
    "يا ساندي خلصت", "I'm done", "I’m done.", "we're done", "We are done!", "Sandy, we're done",
    "done listening", "Hey Sandy, I'm done", "stop listening",
    "خلصت خلصت", "خلاص خلصت", "خلاص خلصنا يا ساندي", "خلصت، خلصت.", "I'm done, I'm done",
    # The everyday ways around it (10 Dec 2026: «خلصت» in a call was not taken).
    "طيب خلصت", "تمام خلصنا", "يلا خلصنا", "خلصت شكراً", "اوكي خلصت يا ساندي", "خلّصت",
    "انتهينا", "بس هيك", "خلاص هيك خلصنا", "وقفي استماع",
    "Okay, I'm done.", "I'm done, thanks", "we're finished", "I'm finished", "all done",
    "That's it.", "that's all", "done", "Sandy, I'm done now",
])
def test_an_exit_phrase_alone_ends_it(said):
    assert is_exit(said)


@pytest.mark.parametrize("said", [
    "خلص", "طيب خلص", "هيك خلص", "خلص خلص", "خلصت الشغل امبارح", "لما خلصنا الاجتماع رحنا", "ساندي شو رأيك؟", "خلصنا من المشروع؟",
    "I'm done with the report", "we're done for the week, right?", "Sandy what do you think",
    "", "ساندي", "خلاص", "خلاص ماشي", "يا ساندي خلاص",
    "طيب خلصت الشغل؟", "are you done with it", "thank you", "شكرا", "تمام", "that's it for the budget",
])
def test_a_sentence_that_only_contains_one_goes_on(said):
    assert not is_exit(said)


def test_the_last_line_with_words_is_what_he_said_last():
    from app.api.voice_ws.listen import is_exit, last_said
    assert is_exit(last_said(["حكي", "خلصت", ""]))
    assert last_said(["", ""]) == ""

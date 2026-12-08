"""Listening mode ends on an exit phrase said alone (`voice_ws/listen.is_exit`), in Arabic and
English alike; a sentence that only contains one goes on being written down."""
from __future__ import annotations

import pytest

from app.api.voice_ws.listen import is_exit


@pytest.mark.parametrize("said", [
    "خلصت", "خلصنا", "خلص", "خلصنا.", "خَلَصْت!", "ساندي خلصنا", "ساندي، خلصنا", "خلصنا يا ساندي",
    "يا ساندي خلصت", "I'm done", "I’m done.", "we're done", "We are done!", "Sandy, we're done",
    "done listening", "Hey Sandy, I'm done", "stop listening",
    "خلصت خلصت", "خلاص خلصت", "خلاص خلصنا يا ساندي", "خلصت، خلصت.", "I'm done, I'm done",
])
def test_an_exit_phrase_alone_ends_it(said):
    assert is_exit(said)


@pytest.mark.parametrize("said", [
    "خلصت الشغل امبارح", "لما خلصنا الاجتماع رحنا", "ساندي شو رأيك؟", "خلصنا من المشروع؟",
    "I'm done with the report", "we're done for the week, right?", "Sandy what do you think",
    "", "ساندي", "خلاص", "خلاص ماشي", "يا ساندي خلاص",
])
def test_a_sentence_that_only_contains_one_goes_on(said):
    assert not is_exit(said)

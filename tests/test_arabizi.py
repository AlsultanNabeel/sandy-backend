"""Arabic in English letters is Arabic: answered in Arabic, never in English."""
from __future__ import annotations

import pytest

from app.brain import lang


@pytest.mark.parametrize("said", [
    "shu akhbarek", "ana ta3ban mn el shughul, shu a3mel", "kifak", "keef 7alek", "mar7aba", "yalla", "bdi arou7 bukra",
    "shukran kteer", "wen el maktabe", "zakkrini bukra sa3a 5", "mish 3aref shu a3mel", "habibti sandy", "shou fi lyom",
])
def test_it_is_arabic(said):
    assert lang.of(said) == lang.AR


@pytest.mark.parametrize("said", [
    "how are you", "call Ana", "remind me at 5pm", "add 2kg rice", "is the b2b deal on", "play mp3", "covid19 news", "the wifi mesh is down",
    "habibi let's go to the mall and buy something", "turn on the 3d printer", "Hala Madrid", "email salam about the fee", "h2o", "7up and chips",
    "what is the 1st step", "log 250ml water", "my iphone15 broke", "tell me about el nino",
])
def test_english_stays_english(said):
    assert lang.of(said) == lang.EN

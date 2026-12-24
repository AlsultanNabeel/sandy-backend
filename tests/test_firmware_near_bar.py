"""She keeps hearing him after a loud wake word.

The bar his speech must clear is a share of how loud the wake word was. A loud close
wake word (4195) set it at 1258 and his normal voice stayed under it for the whole
call: the server heard nothing (loudest 32). The bar now has a ceiling, applied
everywhere it is computed, the follow-the-caller update included.
"""

from __future__ import annotations

import re
from pathlib import Path

from firmware_source import voice_source

MAIN = Path(__file__).resolve().parent.parent / "firmware" / "brain-core" / "main"


def _define(name: str) -> int:
    config = (MAIN / "include" / "config.h").read_text(encoding="utf-8")
    m = re.search(rf"#define {name}\s+(\d+)", config)
    assert m, f"{name} missing from config.h"
    return int(m.group(1))


def test_the_bar_has_a_ceiling_over_its_floor():
    floor, ceiling, pct = _define("VOICE_NEAR_MIN"), _define("VOICE_NEAR_MAX"), _define("VOICE_NEAR_PCT")
    assert floor < ceiling <= 900
    # The wake word from the log no longer lifts the bar over his normal voice.
    assert min(4195 * pct // 100, ceiling) <= 900


def test_every_place_that_sets_the_bar_uses_the_ceiling():
    voice = voice_source()
    start = voice.index("static int near_bar(")
    helper = voice[start:voice.index("\n}\n", start)]
    assert "VOICE_NEAR_MIN" in helper and "VOICE_NEAR_MAX" in helper
    # The wake word and the follow-the-caller update both go through it, and nothing
    # computes the bar by hand any more.
    assert voice.count("near_level = near_bar(caller_level);") == 2
    assert "VOICE_NEAR_PCT / 100" not in voice.replace(helper, "")

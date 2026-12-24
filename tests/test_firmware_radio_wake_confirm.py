"""A wake word over the playing radio mutes it and waits for his words, instead of closing it
(0.13.17, 16 Dec 2026; main took 0.13.16 for the radio hum first). The singer's voice from her own speaker woke the wake word at the start
of each song: the radio closed for an empty call, the call waited out RADIO_CALL_IDLE_MS, and
the station opened again from a fresh connect. Now words from him in RADIO_WAKE_CONFIRM_MS open
the call as before (what he said is kept), and none puts the radio back up where it was.
These checks read the sources."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "firmware" / "brain-core" / "main"


def _src(name: str) -> str:
    return (MAIN / name).read_text(encoding="utf-8")


def _fn(src: str, sig: str) -> str:
    start = src.index(sig)
    i = src.index("{", start)
    depth = 0
    for j in range(i, len(src)):
        if src[j] == "{":
            depth += 1
        elif src[j] == "}":
            depth -= 1
            if depth == 0:
                return src[i:j + 1]
    raise AssertionError(f"unbalanced braces after {sig}")


def _define(name: str) -> str:
    m = re.search(rf"^#define {name}\s+(.+?)(\s*//.*)?$", _src("include/config.h"), re.M)
    assert m, name
    return m.group(1).strip()


def test_the_window_and_its_bars():
    assert _define("RADIO_WAKE_CONFIRM_MS") == "4000"
    assert _define("RADIO_CONFIRM_SPEECH_MS") == "300"
    # Counting starts once the tone is out and the radio is down.
    assert _define("RADIO_CONFIRM_SETTLE_MS") == "600"
    assert int(_define("RADIO_CONFIRM_SETTLE_MS")) > int(_define("VOICE_WAKE_TONE_MS"))


def test_a_wake_over_the_playing_radio_waits_instead_of_asking_for_a_call():
    v = _src("sandy_voice.c")
    assert "static _Atomic int64_t s_radio_confirm_at;" in v
    task = _fn(v, "static void proc_task(")
    woke = task[task.index('ESP_LOGI(TAG, "wake word detected");'):]
    woke = woke[:woke.index("} else {")]
    # Only over a radio that plays: its socket up and past its own hold.
    assert "RADIO_SOCKET() && s_authed && now_ms() >= s_radio_wake_from_ms" in woke
    assert "s_radio_confirm_at = now_ms();" in woke
    # Over the radio the call is not asked for here, and the neck waits for his words.
    assert "if (!over_radio) s_wake_req = true;" in woke
    assert "radio_turn = 90 + off;" in woke
    # What he says meanwhile is kept for the call.
    assert "if ((s_wake_req || s_radio_confirm_at) && s_preroll)" in task


def test_his_words_open_the_call_and_silence_puts_the_radio_back():
    task = _fn(_src("sandy_voice.c"), "static void proc_task(")
    c = task[task.index("if (s_radio_confirm_at && !s_wake_req) {"):]
    c = c[:c.index("#endif")]
    assert "since >= RADIO_CONFIRM_SETTLE_MS && vad && avg >= VOICE_NEAR_MIN" in c
    assert "confirm_ms >= RADIO_CONFIRM_SPEECH_MS" in c
    yes = c[c.index("confirm_ms >= RADIO_CONFIRM_SPEECH_MS"):c.index("since >= RADIO_WAKE_CONFIRM_MS")]
    assert "s_radio_confirm_at = 0;" in yes and "s_wake_req = true;" in yes
    assert "s_turn_to = radio_turn;" in yes
    no = c[c.index("since >= RADIO_WAKE_CONFIRM_MS"):]
    assert "s_radio_confirm_at = 0;" in no
    assert "s_wake_req" not in no                       # no call, the radio stays open
    assert "preroll_drop();" in no                       # the song is not his question
    assert "VOICE_FACE(MOOD_IDLE);" in no                # never left staring (§4.4)
    # A call asked for some other way ends the wait.
    assert "if (s_wake_req) s_radio_confirm_at = 0;" in task


def test_the_radio_is_silent_while_it_waits_and_comes_back_after():
    chunk = _fn(_src("sandy_voice.c"), "static bool radio_chunk(")
    assert ("s_radio_fading ? 0 : s_radio_confirm_at ? 0 : "
            "(s_session_active || s_wake_req) ? RADIO_DUCK_PCT : 100") in chunk


def test_the_radio_closes_only_for_a_call():
    tick = _fn(_src("sandy_voice.c"), "static void radio_tick(")
    assert "if (s_wake_req) {" in tick
    assert "s_radio_confirm_at" not in tick


def test_the_version_is_bumped():
    from app.features.firmware_store import version_key
    declared = re.search(r'#define SANDY_FW_VERSION "([^"]+)"', _src("include/config.h")).group(1)
    assert version_key(declared) >= version_key("0.13.17")
    assert f"firmware `{declared}`" in (ROOT / "firmware" / "brain-core" / "HARDWARE.md").read_text()

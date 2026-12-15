"""Faults the robot's own log and core dump showed on 14 Dec 2026.

The tone, the call's TLS handshake and the neck all started at once on the wake word, and it
froze there. And a signed LAN upload overran the stack it is checked on.
"""

from __future__ import annotations

import re
from pathlib import Path

BRAIN = Path(__file__).resolve().parent.parent / "firmware" / "brain-core"
MAIN = BRAIN / "main"
VOICE = (MAIN / "sandy_voice.c").read_text(encoding="utf-8")


def _define(name: str) -> int:
    config = (MAIN / "include" / "config.h").read_text(encoding="utf-8")
    m = re.search(rf"#define {name}\s+(\d+)", config)
    assert m, f"{name} missing from config.h"
    return int(m.group(1))


def test_the_neck_is_only_moved_once_the_call_is_open():
    assert VOICE.count("servo_move_to(") == 1
    start = VOICE.index("static void neck_turn_tick(void)")
    body = VOICE[start:VOICE.index("\n}\n", start)]
    assert "servo_move_to(" in body
    assert "!s_authed && now_ms() < s_turn_by" in body


def test_the_call_waits_for_the_tone():
    opening = VOICE.index('"opening voice session"')
    # The wake stays pending while it waits: cleared first, his words in that gap were lost.
    wait = VOICE.index("} else if (s_wake_req && now_ms() < s_wake_tone_until) {")
    assert wait < VOICE.index("} else if (s_wake_req) {", wait) < opening
    buzzer = (MAIN / "sandy_buzzer.c").read_text(encoding="utf-8")
    notes = re.search(r"CURIOUS\[\] = \{(.*)\};", buzzer).group(1)
    tone = sum(int(ms) for ms in re.findall(r"\{\d+,(\d+)\}", notes))
    assert _define("VOICE_WAKE_TONE_MS") >= tone


def test_psram_corrects_a_flipped_bit():
    defaults = (BRAIN / "sdkconfig.defaults").read_text(encoding="utf-8")
    assert "CONFIG_SPIRAM_ECC_ENABLE=y" in defaults


def test_the_lan_upload_has_room_to_check_a_signature():
    """At the default 4 KB the check overran another task's memory: every upload ended in a crash."""
    remote = (MAIN / "sandy_remote.c").read_text(encoding="utf-8")
    body = remote[remote.index("static void bind_http(void)"):remote.index("httpd_start(&s_http")]
    assert int(re.search(r"cfg\.stack_size = (\d+);", body).group(1)) >= 8192


def test_she_still_hears_after_the_second_wake_word():
    """From the second wake on, the front end picked a channel that came out flat (mic=32)."""
    body = VOICE[VOICE.index("static bool afe_init(void)"):VOICE.index("create_from_config(cfg)")]
    assert "cfg->fixed_output_channel = true;" in body

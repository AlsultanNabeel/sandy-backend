"""Listening mode on the robot (design phase 8): the hello says it can, the server's mode frame
switches it, the wake word ends it, and its own wider limits replace the talk ones while the
old talk branches stay as they were. These checks read the sources."""

from __future__ import annotations

import re
from pathlib import Path

MAIN = Path(__file__).resolve().parent.parent / "firmware" / "brain-core" / "main"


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


def test_the_hello_says_it_can_listen():
    assert '\\"caps\\":[\\"listen\\"]' in _fn(_src("sandy_voice.c"), "static int build_hello(")


def test_the_mode_frame_switches_and_talk_moves_the_talk_clocks_on():
    body = _fn(_src("sandy_voice.c"), "static void on_ws_text(")
    assert '!strcmp(type, "mode")' in body and '!strcmp(type, "listen_cue")' in body
    talk = body[body.index('!strcmp(mode, "talk")'):]
    assert "s_session_open_ms += t - s_rx.listen_since" in talk
    assert "s_last_rx_audio_ms = t - VOICE_HALF_DUPLEX_TAIL_MS" in talk


def test_the_wake_word_ends_listening_through_the_uplink():
    src = _src("sandy_voice.c")
    assert "s_listen_end_pending = true" in _fn(src, "static void proc_task(")
    tx = _fn(src, "static void ws_tx_task(")
    assert '{\\"type\\":\\"listen_end\\",\\"by\\":\\"wake\\"}' in tx


def test_the_listening_branch_comes_before_the_talk_limits_and_they_are_unchanged():
    body = _fn(_src("sandy_voice.c"), "static void voice_task(")
    listen = body.index("s_rx.mode == CALL_LISTEN")
    talk_cap = body.index("now_ms() - s_session_open_ms > VOICE_SESSION_MAX_MS")
    no_reply = body.index("> VOICE_NO_REPLY_MS")
    assert listen < talk_cap < no_reply
    branch = body[listen:talk_cap]
    for limit in ("VOICE_LISTEN_MAX_MS", "VOICE_LISTEN_IDLE_MS", "VOICE_LISTEN_DEAD_MS"):
        assert limit in branch
    assert branch.count("session_end(\"") == 3


def test_a_session_end_always_leaves_listening():
    src = _src("sandy_voice.c")
    assert "ws_close();" in _fn(src, "static void session_end(")
    assert "rx_new_socket(&s_rx)" in _fn(src, "static void ws_close(")   # test_firmware_rx_rules


def test_listening_limits_are_wider_than_the_servers():
    from app.api.voice_ws import listen
    cfg = _src("include/config.h")

    def ms(name):
        a, b, c = re.search(rf"#define {name}\s+\((\d+) \* (\d+) \* (\d+)\)", cfg).groups()
        return int(a) * int(b) * int(c)

    assert ms("VOICE_LISTEN_MAX_MS") > listen.MAX_S * 1000
    assert ms("VOICE_LISTEN_IDLE_MS") > listen.IDLE_S * 1000


def test_the_listening_face_is_known_and_passes():
    face = _src("sandy_face.c")
    assert re.search(r'\{"listening",\s*MOOD_LISTENING\}', face)
    assert "MOOD_LISTENING" in _fn(face, "static bool mood_is_transient(")
    types = _src("include/sandy_types.h")
    assert types.index("MOOD_LISTENING") < types.index("MOOD_COUNT")

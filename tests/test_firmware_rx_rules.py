"""What the server's frames leave behind on the robot (`sandy_rx_rules.c`), compiled with this
machine's compiler and run: the half sample of a cut frame (F1-04), the mute after a barge-in
(F1-02), listening mode over a dropped link (F1-03), and what goes up after a reconnect (F1-05)."""
from __future__ import annotations

import ctypes
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from firmware_source import voice_source

MAIN = Path(__file__).resolve().parent.parent / "firmware/brain-core/main"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

GLUE = r"""
#include "sandy_rx_rules.h"
#include <string.h>
rx_state_t S;
void reset(void) { memset(&S, 0, sizeof(S)); }
int feed(const uint8_t *p, int len, uint8_t *out) {
    rx_cut_t c = rx_cut(&S, p, (size_t)len);
    int n = 0;
    if (c.has_pair) { memcpy(out, c.pair, 2); n = 2; }
    memcpy(out + n, c.body, c.len);
    return n + (int)c.len;
}
void audio(void) { S.turn_open = true; }
void listen(void) { S.mode = CALL_LISTEN; }
int mode(void) { return S.mode; }
int turn(void) { return S.turn_open; }
int muted(long long now) { return rx_muted(&S, now); }
void barge(long long now) { rx_barge(&S, now, 5000); }
void interrupted(void) { rx_interrupted(&S); }
void end_turn(void) { rx_end_turn(&S); }
int new_socket(void) { return rx_new_socket(&S); }
int stale(int queued, int held, int max) { return (int)tx_stale((size_t)queued, (size_t)held, (size_t)max); }
int keep(int was_open, int words, int talks) { return rx_keep_while_down(was_open, words, talks); }
"""


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    if not CC:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("rx")
    (d / "glue.c").write_text(GLUE)
    subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                    f"-I{MAIN / 'include'}", str(d / "glue.c"), str(MAIN / "sandy_rx_rules.c"),
                    "-o", str(d / "rx.so")], check=True)
    return ctypes.CDLL(str(d / "rx.so"))


@pytest.fixture
def rx(built):
    built.reset()
    return built


def _feed(rx, data: bytes) -> bytes:
    out = ctypes.create_string_buffer(len(data) + 2)
    n = rx.feed(data, len(data), out)
    return out.raw[:n]


@pytest.mark.parametrize("cuts", [[1, 1, 1, 1], [3, 5, 2], [7, 1, 2], [10], [1, 9], [0, 3, 0, 7]])
def test_a_frame_cut_anywhere_comes_out_whole(rx, cuts):
    data, at, out = bytes(range(10)), 0, b""
    for n in cuts:
        piece = _feed(rx, data[at:at + n])
        assert len(piece) % 2 == 0
        out, at = out + piece, at + n
    assert out == data[:at]


def test_a_half_sample_of_a_dropped_link_does_not_shift_the_next_reply(rx):
    assert _feed(rx, b"\x01\x02\x03") == b"\x01\x02"       # the link drops here
    rx.new_socket()
    assert _feed(rx, b"\x0a\x0b\x0c\x0d") == b"\x0a\x0b\x0c\x0d"


def test_talking_over_the_tail_of_a_finished_reply_mutes_nothing(rx):
    rx.audio()
    rx.end_turn()               # all of it is here, still playing
    rx.barge(1000)
    assert not rx.muted(1001), "the start of her next answer is thrown away"


def test_talking_over_a_reply_still_coming_mutes_it_until_the_server_answers(rx):
    rx.audio()
    rx.barge(1000)
    assert rx.muted(1001) and rx.muted(5999) and not rx.muted(6000)
    rx.interrupted()
    assert not rx.muted(1002)
    rx.audio()
    rx.barge(2000)
    rx.end_turn()
    assert not rx.muted(2001)


def test_a_new_socket_starts_clean_and_says_whether_she_was_listening(rx):
    rx.audio()
    rx.barge(1000)
    rx.audio()
    rx.listen()
    assert rx.new_socket() == 1
    assert (rx.mode(), rx.turn(), rx.muted(1001)) == (0, 0, 0)
    assert rx.new_socket() == 0


def test_what_is_kept_while_the_link_is_down(rx):
    assert rx.keep(0, 0, 0) and rx.keep(0, 0, 1)            # not open yet: his question, all of it
    assert rx.keep(1, 1, 0)                                 # dropped: his words
    assert not rx.keep(1, 0, 0) and not rx.keep(1, 1, 1)    # not the room, not her own voice


# Where the voice file uses them: read, since the file itself needs the hardware.

def _part(start: str, end: str) -> str:
    src = voice_source()
    i = src.index(start)
    return src[i:src.index(end, i)]


def test_a_reconnected_call_that_was_listening_ends_and_says_why():
    body = _part('!strcmp(type, "auth_ok")', '!strcmp(type, "interrupted")')
    assert re.search(r"if \(rx_new_socket\(&s_rx\)\) \{.*?server_ended\(", body, re.S)


def test_the_radios_dropped_socket_says_nothing_of_a_call():
    body = _part("case WEBSOCKET_EVENT_DISCONNECTED", "default:")
    radio = body.index("if (s_radio_active)")
    assert radio < body.index("break;", radio) < body.index("status_set(")


def test_a_slow_link_never_cuts_the_question_said_with_the_wake_word(rx):
    """The uplink drops its oldest audio when it falls a second behind, and the oldest is the
    held question: it was counted as extra room, then cut from its start all the same."""
    second, question = 32 * 1024, 48 * 1024
    assert rx.stale(question + second + 4096, question, second) == 0
    assert rx.stale(question + second + 4096, 1024, second) == 0     # its last piece still waits
    assert rx.stale(second + 4096, 0, second) == 4096                # gone up: live audio again
    assert rx.stale(second, 0, second) == 0


def test_only_the_part_of_the_question_that_was_queued_is_held_from_the_trim():
    """Counting what the full buffer refused kept the count above zero for the whole call."""
    voice = voice_source()
    flush = voice[voice.index("static void preroll_flush("):]
    flush = flush[:flush.index("\n}\n")]
    assert "if (mic_send(tmp, n)) s_tx_protected += (uint32_t)n;" in flush
    task = voice[voice.index("void ws_tx_task("):]
    assert "tx_stale(xStreamBufferBytesAvailable(s_tx_stream), s_tx_protected," in task
    assert "s_tx_protected = 0;" in task

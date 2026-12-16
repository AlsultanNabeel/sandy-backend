"""The radio on the robot (design phase 6): its own socket says "mode":"radio", holds the network
as its own owner, plays from its own buffer under her voice without moving her face or her
barge-in, closes for the wake word and opens again after the call, and a quiet call opened over
it ends after RADIO_CALL_IDLE_MS. These checks read the sources."""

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


def _define(name: str) -> str:
    m = re.search(rf"^#define {name}\s+(.+?)(\s*//.*)?$", _src("include/config.h"), re.M)
    assert m, name
    return m.group(1).strip()


def test_the_switch_and_its_limits():
    assert _define("ENABLE_RADIO") == "1"
    assert _define("SANDY_RADIO") == "(ENABLE_RADIO && ENABLE_VOICE && ENABLE_WAKEWORD)"
    assert _define("RADIO_DUCK_PCT") == "15"
    assert _define("RADIO_MAX_MS") == "(255 * 60 * 1000)"          # four and a quarter hours
    assert _define("RADIO_STREAM_BYTES") == "(512 * 1024)"


def test_a_quiet_call_over_the_radio_goes_back_to_it_after_ten_seconds():
    # The owner's choice (9 Dec 2026): ten seconds, a named constant; other calls keep theirs.
    assert _define("RADIO_CALL_IDLE_MS") == "10000"
    assert _define("VOICE_SESSION_IDLE_MS") == "15000"   # the owner's choice, 12 Dec 2026
    v = _src("sandy_voice.c")
    assert "#define CALL_IDLE_MS() (s_call_over_radio ? RADIO_CALL_IDLE_MS : VOICE_SESSION_IDLE_MS)" in v
    assert "#define CALL_IDLE_MS() (VOICE_SESSION_IDLE_MS)" in v            # no radio: as before
    task = _fn(v, "static void voice_task(")
    assert "(now_ms() - s_session_voice_ms) > CALL_IDLE_MS() && !s_playing" in task
    assert "> VOICE_SESSION_IDLE_MS" not in task
    opened = task[task.index("if (opened) {"):]
    assert "s_call_over_radio = s_radio_want;" in opened[:opened.index("} else {")]


def test_its_hello_says_radio_and_its_socket_does_not_reconnect_by_itself():
    v = _src("sandy_voice.c")
    assert 'RADIO_SOCKET() ? ",\\"mode\\":\\"radio\\"" : ""' in _fn(v, "static int build_hello(")
    assert ".disable_auto_reconnect = RADIO_SOCKET()," in _fn(v, "static bool ws_open(")
    assert "char hello[256];" in v


def test_it_holds_the_network_as_its_own_owner():
    assert "NET_OWNER_RADIO = 4," in _src("include/sandy_net_busy.h")
    v = _src("sandy_voice.c")
    assert "net_claim(NET_OWNER_RADIO)" in _fn(v, "static void radio_open(")
    assert "net_release(NET_OWNER_RADIO);" in _fn(v, "static void radio_close(")


def test_its_audio_never_moves_her_face_or_her_barge_in():
    v = _src("sandy_voice.c")
    chunk = _fn(v, "static bool radio_chunk(")
    for hers in ("s_playing", "s_played_ms", "s_out_level"):
        assert hers not in chunk, hers
    rx = _fn(v, "static void radio_rx(")
    assert "s_radio_stream" in rx and "s_spk_stream" not in rx and "s_last_rx_audio_ms" not in rx
    event = _fn(v, "static void on_ws_event(")
    radio = event[event.index("if (s_radio_active) {"):]
    assert radio.index("break;") < radio.index("s_last_rx_audio_ms")   # before her bookkeeping
    # Under her voice: the mouth's level is summed before the radio is added.
    spk = _fn(v, "static void spk_task(")
    assert spk.index("sum += v[i] < 0 ? -v[i] : v[i];") < spk.index("spk_apply(s_radio_mix[i])")


def test_the_wake_word_ducks_it_and_closes_it_and_the_call_runs_as_always():
    v = _src("sandy_voice.c")
    chunk = _fn(v, "static bool radio_chunk(")
    assert "(s_session_active || s_wake_req) ? RADIO_DUCK_PCT : 100" in chunk
    tick = _fn(v, "static void radio_tick(")
    wake = tick[tick.index("if (s_wake_req) {"):]
    assert wake.index("radio_close(\"wake\");") < wake.index("} else if")
    assert "s_radio_want = false" not in wake[:wake.index("} else if")]     # opens again after
    assert "if (!s_radio_want || s_session_active || s_wake_req" in tick
    task = _fn(v, "static void voice_task(")
    assert task.index("radio_tick();") < task.index("net_claim(NET_OWNER_VOICE)")


def test_a_drop_retries_three_ten_thirty_then_stops():
    v = _src("sandy_voice.c")
    retry = _fn(v, "static void radio_retry(")
    assert "{ 3000, 10000, 30000 }" in retry and "s_radio_want = false;" in retry


def test_the_frames_and_the_broker_command():
    v = _src("sandy_voice.c")
    text = _fn(v, "static void on_ws_text(")
    assert '!strcmp(type, "radio")' in text and '!strcmp(type, "radio_end")' in text
    end = _fn(v, "static void on_radio_end(")
    assert '"restart"' in end and '"sleep"' in end
    m = _src("sandy_mqtt.c")
    assert '!strcmp(out, "radio") && !strcmp(val, "open")) voice_radio_open();' in m
    assert '!strcmp(out, "radio");' in _fn(m, "static bool _is_one_shot(")    # never retained
    assert '#define RADIO_CAPS ",\\"radio\\""' in m and 'FACE_CAPS RADIO_CAPS "]' in m


def test_the_wake_word_waits_out_the_radio_s_handshake():
    """12 Dec 2026: four times in a row she woke 0.1 to 0.6 s after the radio's auth_ok, in a
    quiet room, before any station audio had come, and the radio closed for a call nobody
    asked for. The wake word now counts over the radio only RADIO_WAKE_AFTER_MS after its
    auth_ok; once it plays he can still say it to talk."""
    v = _src("sandy_voice.c")
    assert int(_define("RADIO_WAKE_AFTER_MS")) >= 1600   # the front end's 1.6 s buffer
    opener = _fn(v, "static void radio_open(void)")
    held = opener.index("s_radio_wake_from_ms = INT64_MAX")
    assert held < opener.index("ws_open()")                       # held while it connects
    assert "s_radio_wake_from_ms = 0" in opener[opener.index("if (!opened)"):]
    auth = v[v.index('"auth ok, the radio plays"'):v.index('"auth ok, streaming"')]
    assert "s_radio_wake_from_ms = now_ms() + RADIO_WAKE_AFTER_MS" in auth
    assert "s_radio_wake_from_ms = 0" in _fn(v, "static void radio_close(const char *why)")
    proc = _fn(v, "static void proc_task(void *arg)")
    guard = proc.index("now_ms() < s_radio_wake_from_ms")
    assert "wake = false" in proc[guard:guard + 400]
    # Before the wake sets his loudness or asks for a call, and only with no call open.
    assert guard < proc.index("if (wake) {") < proc.index("s_wake_req = true")
    assert "!s_session_active && now_ms() < s_radio_wake_from_ms" in proc
    # Once it plays, the wake word still closes it for the call (the owner's way to talk).
    tick = _fn(v, "static void radio_tick(void)")
    assert 'if (s_wake_req) {' in tick


def test_the_wake_hold_came_back_without_the_task_changes():
    """fdcf3b4 brought the hold together with lwIP pinned to core 0 and the echo feed at
    priority 6, and that broke her voice on the robot (reverted in 03b645d). The hold is back
    alone: the feed and lwIP stay as they were."""
    v = _src("sandy_voice.c")
    assert 'xTaskCreatePinnedToCore(feed_task, "voice_feed", 5120, NULL, 4, NULL, 1)' in v
    defaults = (MAIN.parent / "sdkconfig.defaults").read_text(encoding="utf-8")
    assert "CONFIG_LWIP_TCPIP_TASK_AFFINITY_CPU0" not in defaults

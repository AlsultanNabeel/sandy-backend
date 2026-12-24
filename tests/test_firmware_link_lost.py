"""LINK LOST as she starts to speak (firmware 0.13.20, 20 Dec 2026).

Her voice cut and the robot showed LINK LOST, most often just as her reply began: the moment
the server sends up to ten seconds of her audio at once (`_OUT_AHEAD_MAX_S`). The client task
reads that audio holding the TLS session's turn (`sandy_ws_tls.c`) for one TLS read, which on
a slow moment of the Wi-Fi can take seconds for one record. The uplink's write waited for the
turn only as long as its own four-second timeout, then gave up having sent nothing, and
esp_websocket_client takes any failed write for a dead link: it drops the connection, the
board says LINK LOST and her voice stops. The read side itself waits ten seconds
(`network_timeout_ms`) before calling the link dead.

So a write waits for its turn as long as a read can hold it, a write's own timeout is the
link's, the session manager's hang-up comes after both, and every drop of a live link leaves
an event that says what the socket was doing, so the next one names its cause.
These checks read the sources."""

from __future__ import annotations

import re
from pathlib import Path

from firmware_source import voice_source

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "firmware" / "brain-core" / "main"


def _src(name: str) -> str:
    return (MAIN / name).read_text(encoding="utf-8")


def _body(src: str, sig: str) -> str:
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


def _define(src: str, name: str) -> int:
    m = re.search(rf"^#define {name}\s+(\d+)", src, re.M)
    assert m, name
    return int(m.group(1))


def _network_timeout_ms() -> int:
    m = re.search(r"\.network_timeout_ms = (\w+),", voice_source())
    assert m
    value = m.group(1)
    return int(value) if value.isdigit() else _define(voice_source(), value)


def test_a_write_waits_for_its_turn_as_long_as_a_read_can_hold_it():
    tls = _src("sandy_ws_tls.c")
    wait = _define(tls, "TURN_WAIT_MAX_MS")
    assert wait >= _network_timeout_ms()
    write = _body(tls, "static int turn_write(")
    take = re.search(r"xSemaphoreTake\(s_turn, (\w+)\)", write)
    assert take, "the write must take the turn"
    # The wait for the turn is not the write's own timeout: giving up there sends nothing,
    # and the client then drops a link that was fine.
    assert "pdMS_TO_TICKS(timeout_ms)" not in write.split("xSemaphoreTake(s_turn", 1)[0]
    assert "TURN_WAIT_MAX_MS" in write.split("xSemaphoreTake(s_turn", 1)[0]


def test_the_uplink_gives_up_on_a_write_no_sooner_than_the_link_does():
    voice = voice_source()
    send = _define(voice, "TX_SEND_TIMEOUT_MS")
    assert send >= _network_timeout_ms()
    # A send can wait for its turn and then write; the hang-up comes after both.
    stuck = _define(voice, "TX_STUCK_MS")
    assert stuck > _define(_src("sandy_ws_tls.c"), "TURN_WAIT_MAX_MS") + send


def test_the_tls_turn_keeps_what_it_saw_for_the_drop():
    tls = _src("sandy_ws_tls.c")
    header = _src("include/sandy_ws_tls.h")
    assert "int ws_tls_report(char *out, size_t cap);" in header
    read = _body(tls, "static int turn_read(")
    write = _body(tls, "static int turn_write(")
    # How long a read held the turn, how long a write waited, and what failed last.
    assert "s_hold_max_ms" in read
    assert "s_wait_max_ms" in write
    for kind in ("FAIL_TURN_WAIT", "FAIL_WRITE_TIMEOUT", "FAIL_WRITE_ERROR"):
        assert kind in write, kind
    for kind in ("FAIL_READ_ERROR", "FAIL_READ_FIN"):
        assert kind in read, kind
    report = _body(tls, "int ws_tls_report(")
    # Read once per drop, then counted again from zero: a reconnect is a new socket.
    assert "atomic_exchange(&s_hold_max_ms, 0)" in report
    assert "atomic_exchange(&s_wait_max_ms, 0)" in report
    assert "atomic_exchange(&s_fail, FAIL_NONE)" in report


def test_every_drop_of_a_live_link_leaves_an_event_with_its_cause():
    voice = voice_source()
    handler = _body(voice, "static void on_ws_event(")
    case = handler[handler.index("case WEBSOCKET_EVENT_DISCONNECTED:"):]
    case = case[:case.index("break;")]
    # Once per drop: each failed reconnect after it also says DISCONNECTED.
    assert "if (atomic_exchange(&s_drop_due, false)) link_drop_event();" in case
    on_auth = voice[voice.index('if (!strcmp(type, "auth_ok"))'):]
    assert "s_drop_due = true;" in on_auth[:on_auth.index("auth ok, streaming")]
    # Her own hang-up is not a drop.
    assert "s_drop_due = false;" in _body(voice, "void ws_close(")
    drop = _body(voice, "static void link_drop_event(")
    assert "ws_tls_report(" in drop
    assert "wifi_sandy_rssi()" in drop
    assert "s_last_rx_audio_ms" in drop        # how long since her audio last came
    assert 'events_add("call", "link_dropped", d);' in drop


def test_the_app_names_the_drop_in_both_languages():
    words = (ROOT / "ios" / "SandyApp" / "Localization" / "L10n+Robot.swift").read_text(encoding="utf-8")
    assert words.count('"events.why.link_dropped":') == 2


def test_the_version_is_bumped():
    from app.features.firmware_store import version_key
    declared = re.search(r'#define SANDY_FW_VERSION "([^"]+)"', _src("include/config.h")).group(1)
    assert version_key(declared) >= version_key("0.13.20")
    assert f"firmware `{declared}`" in (ROOT / "firmware" / "brain-core" / "HARDWARE.md").read_text()

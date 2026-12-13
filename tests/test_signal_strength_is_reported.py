"""«صوتي ما عم يوصل» — and the one number that says why.

The board tells the owner the link is too slow to carry her voice. That warning
has at least three causes which look identical on her face: a weak radio link, a
busy server, and a board that cannot encode fast enough. The signal strength
separates the first from the other two immediately — below roughly -75 dBm the
link cannot carry real-time audio no matter how healthy everything else is.

The brain, the only board that carries live audio, was not reporting it.
Diagnosing "slow net" therefore meant guessing between the router, the
server and the code, which is the same shape of problem as the disconnect reason
that was being logged and thrown away.
"""

from __future__ import annotations

import os
from pathlib import Path

import mongomock
import pytest

os.environ.setdefault("JWT_SECRET", "test-secret-for-rssi")

from app.features import node_store  # noqa: E402
from app.utils.user_profiles import active_user_profile_context  # noqa: E402

_ROOT = Path(__file__).resolve().parent.parent


def _read(rel: str) -> str:
    return (_ROOT / rel).read_text(encoding="utf-8")


def as_tenant(tenant_id):
    return active_user_profile_context(
        {"chat_id": tenant_id, "permissions": "all", "relation": "user"}
    )


@pytest.fixture()
def db():
    database = mongomock.MongoClient().db
    node_store.init_node_store(database)
    return database


def test_the_brain_reports_signal_strength_in_its_heartbeat():
    fw = _read("firmware/brain-core/main/sandy_mqtt.c")
    assert '\\"rssi\\":%d' in fw, "the brain's heartbeat carries no signal strength"
    assert "wifi_sandy_rssi()" in fw


def test_the_slow_link_warning_carries_the_numbers_that_explain_it():
    """A warning that names the symptom and not the measurement sends the reader
    to the wrong layer. The queue depth and the signal strength are the two that
    decide which layer it is."""
    voice = _read("firmware/brain-core/main/sandy_voice.c")
    assert "audio backing up:" in voice
    assert "wifi_sandy_rssi()" in voice
    assert "queued" in voice


def test_signal_strength_survives_the_heartbeat_allowlist(db):
    """node_store keeps only the telemetry keys it recognises, so a field the
    firmware sends and the allowlist has never heard of is dropped in silence —
    the board reports it, the app never sees it, and nothing errors."""
    with as_tenant("tenant-a"):
        node_store.pair_node("8421", label="ساندي")
        node_store.ingest_status("8421", telemetry={"rssi": -77, "ip": "192.168.8.103"})
        node = node_store.get_node("8421") or {}
        assert node["telemetry"]["rssi"] == -77, "signal strength was filtered out"


def test_the_warning_distinguishes_a_weak_radio_from_a_stalled_link():
    """The old single state told the owner to move closer to the router. When
    the signal is strong that is worse than silence: it sends them to fix the
    one part that is working, and the robot looks wrong about its own house."""
    status_h = _read("firmware/brain-core/main/include/sandy_status.h")
    assert "SANDY_ST_LINK_STALL" in status_h

    table = _read("firmware/brain-core/main/sandy_status.c")
    assert "LINK STALL" in table
    # Only the weak-signal state may tell them to move the robot.
    weak = table[table.index("SANDY_ST_NET_SLOW"):table.index("SANDY_ST_LINK_STALL")]
    stall = table[table.index("[SANDY_ST_LINK_STALL]"):]
    assert "قرّبني ع الراوتر" in weak
    assert "قرّبني ع الراوتر" not in stall.split("},")[0]

    voice = _read("firmware/brain-core/main/sandy_voice.c")
    assert "TX_WEAK_RSSI_DBM" in voice
    assert "weak ? SANDY_ST_NET_SLOW : SANDY_ST_LINK_STALL" in voice


def test_nothing_leaves_the_buffer_that_cannot_be_sent():
    """The uplink used to read a chunk and then try for the socket, and give up
    on the chunk if the socket was busy — but the read had already removed it, so
    giving up deleted the audio rather than delaying it. A hole in the middle of
    a word, on a fast network, with nothing logged.

    Taking the lock first is the fix: a busy socket costs latency, which the
    queue absorbs and the backlog warning reports, instead of costing words that
    nothing could report because they were gone.
    """
    voice = _read("firmware/brain-core/main/sandy_voice.c")
    body = voice[voice.index("static void ws_tx_task"):]
    body = body[:body.index("\n}\n")]

    i_lock = body.index("xSemaphoreTake(s_ws_mutex")
    i_read = body.index("xStreamBufferReceive(s_tx_stream")
    assert i_lock < i_read, (
        "the audio is read before the socket is secured — a busy socket deletes "
        "it again")

    # And the read must not block while the lock is held, or a session teardown
    # queues behind a silent microphone.
    read_call = body[i_read:i_read + 160]
    assert "TX_CHUNK_BYTES, 0)" in read_call, "blocking read inside the lock"

    assert "s_tx_lock_drops++" in body, "socket contention is invisible again"

    # And the same rule for a dead socket: check before reading, not after.
    i_live = body.index("esp_websocket_client_is_connected")
    assert i_live < i_read, (
        "the audio is read before the socket is known to be alive — a dropped "
        "link deletes it instead of holding it")


def test_the_board_asks_the_client_whether_it_is_connected():
    """`s_authed` is our belief; the client knows.

    The two can disagree: the socket can be gone while the DISCONNECTED event
    has not arrived. The uplink then pushed a chunk at a dead client ten times a
    second — a flood that buries every other line in the 8 KB remote log — while
    the board went on believing it was in a call. `authed=1` with nothing
    reaching anyone is what "she stopped mid-sentence and never came back" looks
    like from the inside.
    """
    voice = _read("firmware/brain-core/main/sandy_voice.c")
    assert "esp_websocket_client_is_connected(s_client)" in voice

    # Disagreement must start the existing grace timer rather than be papered
    # over — that is what waits for the auto-reconnect and hangs up only if it
    # never comes.
    tx = voice[voice.index("static void ws_tx_task"):]
    tx = tx[:tx.index("\n}\n")]
    assert "s_authed = false;" in tx
    assert "s_link_lost_ms = now_ms();" in tx


def test_the_uplink_bounds_how_old_its_audio_can_be():
    """Ninety-one kilobytes were observed queued — nearly three seconds.

    A backlog is not only slowness, it is age: audio behind three seconds of
    other audio describes a sentence the person finished saying three seconds
    ago, and she answers it as though it were now. Sending it faithfully is
    worse than dropping it — it is what makes her feel stuck rather than slow.

    This is the same operation as the bug fixed earlier and the opposite
    decision. That one deleted a chunk by accident, mid-word, and told nobody.
    This is a written policy with a threshold and a counter, which is the whole
    difference.
    """
    voice = _read("firmware/brain-core/main/sandy_voice.c")
    assert "TX_MAX_LATENCY_BYTES" in voice
    assert "s_tx_stale_bytes" in voice

    # One second of 16 kHz 16-bit mono is 32000 bytes. More than about two and
    # the conversation stops feeling live.
    import re
    m = re.search(r"#define TX_MAX_LATENCY_BYTES\s+\((\d+) \* 1024\)", voice)
    assert m, "the latency cap is gone"
    assert int(m.group(1)) * 1024 <= 64_000, "the cap allows more than two seconds"

    # And it must drop the OLDEST — dropping what just arrived keeps the stale
    # audio and throws away the current word, which is backwards.
    tx = voice[voice.index("static void ws_tx_task"):]
    i_drop = tx.index("TX_MAX_LATENCY_BYTES")
    i_send = tx.index("esp_websocket_client_send_bin")
    assert i_drop < i_send, "the catch-up runs after the send instead of before"


def test_the_websocket_client_has_a_lock_per_direction():
    """The mic never waits behind her audio, and the TLS session is never used twice at once.

    esp_websocket_client's task holds its one client lock for a whole frame read and our
    data handler, and on the same core it outranks the uplink: while her reply streams in
    it takes the lock back before the uplink runs, and the mic queued three seconds
    (`Could not lock ws-client within 400 timeout`, only while talking=1). The component's
    separate TX lock frees the writer from that lock.

    But with it the client task reads (mbedtls_ssl_read) while our uplink writes
    (mbedtls_ssl_write) on the same TLS session, which mbedTLS does not allow: records
    broke both ways on a good signal (-0x7180 here, H26 "bad TLS record" at Heroku, LINK
    LOST). So every call into the voice socket's TLS session takes one short turn lock
    (sandy_ws_tls.c): held only inside one TLS read or write, never while waiting for data,
    and a waiting write goes before the next read.
    """
    defaults = _read("firmware/brain-core/sdkconfig.defaults")
    assert "CONFIG_ESP_WS_CLIENT_SEPARATE_TX_LOCK=y" in defaults

    # sdkconfig.defaults does not override a key the generated sdkconfig already
    # carries, and it carried this one as "not set" — so a build could quietly
    # keep the single lock while the defaults file claimed otherwise.
    generated = _ROOT / "firmware" / "brain-core" / "sdkconfig"
    if generated.exists():
        text = generated.read_text(encoding="utf-8")
        assert "# CONFIG_ESP_WS_CLIENT_SEPARATE_TX_LOCK is not set" not in text, (
            "the generated config still disables the separate TX lock")

    # The voice socket is built on our own transport, with the turn lock in it.
    voice = _read("firmware/brain-core/main/sandy_voice.c")
    assert "cfg.ext_transport = ws_tls_transport_new(" in voice
    i_destroy = voice.index("esp_websocket_client_destroy(s_client);\n        s_client = NULL;\n    }\n"
                            "    ws_transports_free();")
    assert i_destroy > 0, "the transports must be freed after the client that used them"

    tls = _read("firmware/brain-core/main/sandy_ws_tls.c")
    # Every call that touches the TLS session goes through the turn.
    for call in ("_connect", "_read", "_write", "_close"):
        assert f"tls->{call} = turn{call};" in tls, f"TLS {call} is not behind the turn lock"

    def body(name: str) -> str:
        start = tls.index(f"static int {name}(")
        return tls[start:tls.index("\n}\n", start)]

    read = body("turn_read")
    # Waiting for data happens before the lock, never inside it.
    assert read.index("esp_transport_poll_read(") < read.index("xSemaphoreTake(s_turn")
    # A waiting write goes first (the client task outranks the uplink on its core).
    assert "s_writers" in read and read.index("s_writers") < read.index("xSemaphoreTake(s_turn")
    write = body("turn_write")
    assert write.index("atomic_fetch_add(&s_writers") < write.index("xSemaphoreTake(s_turn")
    assert "xSemaphoreGive(s_write_done)" in write

"""The board tells the server what happened on her (0.13.17, 16 Dec 2026): every boot with its
reset reason and why she restarted herself, the crash summary from the core dump on the boot
after a crash, every wake word, call and radio open and close with its reason, every part's
status change (LINK LOST, NO WIFI, LOW MEMORY) and the Wi-Fi and server drops. Each goes to
`sandy/node/<id>/event`, where the server keeps it thirty days (robot_events.py), so «why did
the radio stop?» and «why did she restart?» need no cable. These checks read the sources."""

from __future__ import annotations

import re
from pathlib import Path

from app.features import robot_events
from app.features.node_store import KNOWN_CAPABILITIES

ROOT = Path(__file__).resolve().parent.parent
MAIN = ROOT / "firmware" / "brain-core" / "main"
WORD = re.compile(r"^[a-z0-9_]{1,24}$")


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


def _define(name: str) -> int:
    m = re.search(rf"^#define {name}\s+(\d+)", _src("include/config.h"), re.M)
    assert m, name
    return int(m.group(1))


def test_the_module_is_built_with_the_core_dump_reader():
    cmake = (MAIN / "CMakeLists.txt").read_text(encoding="utf-8")
    assert '"sandy_events.c"' in cmake
    requires = cmake.split("REQUIRES", 1)[1]
    assert re.search(r"^\s+espcoredump\s*$", requires, re.M)
    assert (MAIN / "include" / "sandy_events.h").exists()


def test_reset_reasons_are_the_servers_words_in_the_same_order():
    src = _src("sandy_events.c")
    body = re.search(r"REASONS\[\] = \{(.*?)\};", src, re.S).group(1)
    assert tuple(re.findall(r'"([a-z_]+)"', body)) == robot_events.RESET_REASONS


def test_every_kind_she_sends_is_one_the_server_keeps():
    kinds = set()
    for path in MAIN.glob("*.c"):
        kinds |= set(re.findall(r'events_add\("([a-z_]+)"', path.read_text(encoding="utf-8")))
    assert kinds, "no events added anywhere"
    assert kinds <= robot_events.KINDS, kinds - robot_events.KINDS
    assert {"boot", "crash", "wake", "call", "radio", "status", "wifi"} <= kinds


def test_every_why_word_passes_the_servers_check():
    for path in MAIN.glob("*.c"):
        src = path.read_text(encoding="utf-8")
        for why in re.findall(r'events_add\("[a-z_]+", "([^"]*)"', src):
            assert WORD.match(why), (path.name, why)
        for why in re.findall(r'(?:session_end|radio_close|events_note_restart|health_restart)'
                              r'\("([^"]*)"\)', src):
            assert WORD.match(why), (path.name, why)


def test_boot_says_the_reset_reason_and_reads_the_crash_summary():
    src = _src("sandy_events.c")
    boot = _fn(src, "void events_boot(void)")
    assert "esp_reset_reason()" in boot
    assert 'events_add("boot", reason_word(r)' in boot
    assert "health_caught()" in boot   # the tasks the watchdog caught
    assert "add_crash()" in boot
    crash = _fn(src, "static void add_crash(void)")
    assert "esp_core_dump_get_summary" in crash
    assert "exc_task" in crash and "exc_pc" in crash and "exc_bt_info" in crash
    assert "esp_core_dump_erase" not in src   # the dump stays for a cable too
    main = _src("sandy_main.c")
    assert main.index("health_boot();") < main.index("events_boot();") < main.index("nvs_sandy_init")


def test_every_restart_she_chooses_says_why_first():
    for name in ("sandy_remote.c", "sandy_ota.c", "sandy_wifi.c", "sandy_provision.c",
                 "sandy_health.c"):
        src = _src(name)
        for m in re.finditer(r"\besp_restart\(\);", src):
            before = src[max(0, m.start() - 400):m.start()]
            assert "events_note_restart(" in before, name
    assert "events_note_restart(why)" in _fn(_src("sandy_health.c"),
                                              "void health_restart(const char *why)")


def test_every_call_and_radio_close_carries_its_reason():
    src = _src("sandy_voice.c")
    assert "session_end();" not in src
    assert "radio_close();" not in src
    assert 'events_add("call", why, err' in _fn(src, "static void session_end(const char *why)")
    assert 'events_add("radio", why, err' in _fn(src, "static void radio_close(const char *why)")
    for why in ("link_lost", "idle", "no_reply", "server_ended", "stuck", "cap"):
        assert f'"{why}"' in src, why
    for why in ("wake", "dropped", "refused", "cap", "stopped", "server_restart"):
        assert f'radio_close("{why}")' in src or f'"{why}"' in src, why
    assert 'events_add("call", "open_failed", failed)' in src
    assert 'events_add("call", "open", NULL)' in src
    assert 'events_add("radio", "open", NULL)' in src


def test_wake_words_and_the_radio_wait_are_kept():
    src = _src("sandy_voice.c")
    assert 'events_add("wake", over_radio ? "over_radio" : "heard", NULL)' in src
    assert 'events_add("wake", "radio_words", NULL)' in src
    assert 'events_add("wake", "radio_song", NULL)' in src


def test_status_changes_and_network_drops_are_kept():
    status = _fn(_src("sandy_status.c"), "void status_set(sandy_part_t part, sandy_status_t st)")
    same = status.index("if (s_part[part] == (int)st)")
    assert status.index('events_add("status", TABLE[st].id, PART_NAME[part])') > same
    wifi = _src("sandy_wifi.c")
    assert 'events_add("wifi", "lost", d)' in wifi
    assert 'events_add("wifi", "connected", NULL)' in wifi
    mqtt = _src("sandy_mqtt.c")
    assert 'events_add("wifi", "server_lost", NULL)' in mqtt
    assert 'events_add("wifi", "server_back", NULL)' in mqtt


def test_sent_on_the_event_topic_at_qos1_under_the_servers_limit():
    mqtt = _src("sandy_mqtt.c")
    send = _fn(mqtt, "static bool send_event(const char *json)")
    assert '"%s/event"' in send
    assert "esp_mqtt_client_enqueue(s_client, topic, json, 0, 1, 0, true)" in send
    task = _fn(mqtt, "static void _status_task(void *arg)")
    assert "if (s_up) events_flush(send_event, EVENTS_PER_BEAT);" in task
    beats_a_minute = 60000 // _define("MQTT_STATUS_INTERVAL_MS")
    assert _define("EVENTS_PER_BEAT") * beats_a_minute < robot_events.PER_MINUTE
    # The JSON is the one the server reads.
    flush = _fn(_src("sandy_events.c"), "void events_flush(bool (*send)(const char *json), int max)")
    for key in ('\\"k\\"', '\\"why\\"', '\\"d\\"', '\\"t\\"', '\\"up\\"'):
        assert key in flush, key


def test_she_says_she_sends_events():
    assert '\\"events\\"' in _src("sandy_mqtt.c").split('"\\"capabilities\\":[', 1)[1][:120]
    assert robot_events.CAPABILITY in KNOWN_CAPABILITIES


def test_a_dropped_socket_says_which_side_broke_it():
    """16 Dec 2026, his logs: the radio dropped twice, 14 s and 43 s in, and the server's router
    saw a bad TLS record from her each time. The socket's own error (esp-tls, mbedtls, errno) now
    rides on the event that ends the radio or the call, so the next drop says whether a record
    came in damaged (mbedtls -0x7180) or her own send failed."""
    src = _src("sandy_voice.c")
    handler = _fn(src, "static void on_ws_event(")
    assert "case WEBSOCKET_EVENT_ERROR:" in handler and "ws_err_keep(ev)" in handler
    keep = _fn(src, "static void ws_err_keep(")
    for field in ("esp_tls_last_esp_err", "esp_tls_stack_err", "esp_transport_sock_errno"):
        assert field in keep, field
    for sig, kind in (("static void session_end(const char *why)", "call"),
                      ("static void radio_close(const char *why)", "radio")):
        body = _fn(src, sig)
        assert body.index("ws_err_take(err") < body.index(f'events_add("{kind}", why, err[0] ? err : NULL)')
    assert "ws_err_take(stale" in _fn(src, "static bool ws_open(void)")   # not the last socket's

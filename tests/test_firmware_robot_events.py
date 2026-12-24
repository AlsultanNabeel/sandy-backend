"""The board tells the server what happened on her (0.13.17, 16 Dec 2026): every boot with its
reset reason and why she restarted herself, the crash summary from the core dump on the boot
after a crash, every wake word, call and radio open and close with its reason, every part's
status change (LINK LOST, NO WIFI, LOW MEMORY) and the Wi-Fi and server drops. Each goes to
`<id>/event`, where the server keeps it thirty days (robot_events.py), so «why did
the radio stop?» and «why did she restart?» need no cable. These checks read the sources."""

from __future__ import annotations

import os
import re
from pathlib import Path

import pytest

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


def _code(src: str) -> str:
    """The source with its comments taken out."""
    src = re.sub(r"/\*.*?\*/", "", src, flags=re.S)
    return re.sub(r"//[^\n]*", "", src)


def test_the_crash_reader_is_built_with_esp_idf_6():
    """ESP-IDF 6 has no dump format option (ELF is the only one): gating on
    CONFIG_ESP_COREDUMP_DATA_FORMAT_ELF compiled the reader out, and 0.13.24's interrupt
    watchdog restart came with a boot event but no crash event."""
    code = _code(_src("sandy_events.c"))
    assert "DATA_FORMAT" not in code
    assert re.search(r"^#if CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH\s*$", code, re.M)
    defaults = (MAIN.parent / "sdkconfig.defaults").read_text(encoding="utf-8")
    assert re.search(r"^CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH=y$", defaults, re.M)


def test_a_crash_with_no_readable_dump_says_why():
    crash = _fn(_src("sandy_events.c"), "static void add_crash(void)")
    assert 'events_add("crash", "no_dump", esp_err_to_name(' in crash
    assert 'events_add("crash", "no_summary", esp_err_to_name(' in crash
    for why in ("no_dump", "no_memory", "no_summary"):
        assert WORD.match(why)


def test_every_config_name_the_board_tests_exists_in_esp_idf():
    """A Kconfig name that ESP-IDF dropped reads as 0 with no warning. Checked against the
    ESP-IDF the build uses, where one is installed (not in CI)."""
    idf = Path(os.environ.get("IDF_PATH") or Path.home() / ".espressif/v6.0.1/esp-idf")
    if not (idf / "components").is_dir():
        pytest.skip("no ESP-IDF here")
    kconfig = ""
    for root in (idf / "components", MAIN.parent / "managed_components", MAIN):
        for f in root.rglob("Kconfig*"):
            kconfig += f.read_text(encoding="utf-8", errors="ignore")
    known = set(re.findall(r"^\s*(?:menu)?config\s+([A-Z0-9_]+)", kconfig, re.M))
    missing = set()
    for f in sorted(MAIN.rglob("*.[ch]")):
        for line in _code(f.read_text(encoding="utf-8", errors="ignore")).splitlines():
            if line.lstrip().startswith("#"):
                for name in re.findall(r"\bCONFIG_([A-Z0-9_]+)", line):
                    if name not in known:
                        missing.add(f"{f.name}: CONFIG_{name}")
    assert not missing, sorted(missing)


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
    assert 'events_add("call", why, d)' in _fn(src, "static void session_end(const char *why)")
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
    link = _src("sandy_link.c")
    assert 'events_add("wifi", "server_lost", NULL)' in link
    assert 'events_add("wifi", "server_back", NULL)' in link


def test_sent_on_the_link_under_the_servers_limit():
    link = _src("sandy_link.c")
    assert '\\"type\\":\\"event\\",\\"e\\":%s' in _fn(link, "static bool send_event(const char *json)")
    hold = _fn(link, "static link_end_t hold_link(bool *steady)")
    assert "events_flush(send_event, LINK_EVENTS_EACH);" in hold
    turns_a_minute = 60000 // _define("LINK_EVENTS_MS")
    assert _define("LINK_EVENTS_EACH") * turns_a_minute < robot_events.PER_MINUTE
    # The JSON is the one the server reads.
    flush = _fn(_src("sandy_events.c"), "void events_flush(bool (*send)(const char *json), int max)")
    for key in ('\\"k\\"', '\\"why\\"', '\\"d\\"', '\\"t\\"', '\\"up\\"'):
        assert key in flush, key


def test_she_says_she_sends_events():
    caps = _fn(_src("sandy_commands.c"), "const char *commands_capabilities_json(void)")
    assert '\\"events\\"' in caps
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
    end = _fn(src, "static void session_end(const char *why)")
    assert end.index("ws_err_take(err") < end.index('snprintf(d + n, sizeof(d) - n, "; %s", err)') \
        < end.index('events_add("call", why, d)')
    close = _fn(src, "static void radio_close(const char *why)")
    assert close.index("ws_err_take(err") < close.index('events_add("radio", why, err[0] ? err : NULL)')
    assert "ws_err_take(stale" in _fn(src, "static bool ws_open(void)")   # not the last socket's


def test_a_call_ends_with_its_playback():
    """23 Dec 2026: her sound came choppy, the server sent it with no error, and the board's
    playback numbers were only on the cable. The call's end event carries them now."""
    src = _src("sandy_voice.c")
    end = _fn(src, "static void session_end(const char *why)")
    assert end.index("call_play_report(d, sizeof(d))") < end.index('events_add("call", why, d)')
    report = _fn(src, "static void call_play_report(char *out, size_t cap)")
    assert '"gaps %d lost %u wait %d cushion %u rssi %d"' in report
    for part in ("s_spk_gaps - s_call_gaps0", "s_spk_drop_bytes - s_call_drop0",
                 "s_call_wait_max_ms", "s_call_cushion_max", "wifi_sandy_rssi()"):
        assert part in report, part
    start = _fn(src, "static void call_play_start(void)")
    for part in ("s_call_gaps0 = s_spk_gaps", "s_call_drop0 = s_spk_drop_bytes",
                 "s_call_cushion_max = s_prebuf", "s_call_wait_max_ms = 0", "s_rx_piece_ms = 0"):
        assert part in start, part
    opened = src.index('events_add("call", "open", NULL)')
    assert src.rindex("call_play_start();", 0, opened) > src.rindex("s_session_open_ms = now_ms();", 0, opened)
    # The wait is measured inside one reply only, where the pieces arrive.
    handler = _fn(src, "static void on_ws_event(")
    assert "if (s_rx.turn_open && s_rx_piece_ms && t_piece - s_rx_piece_ms > s_call_wait_max_ms)" in handler
    assert "if (s_prebuf > s_call_cushion_max) s_call_cushion_max = s_prebuf;" in _fn(src, "static void spk_task(")


def test_the_longest_call_end_fits_what_the_server_keeps():
    """Playback, then the socket's error: within the server's 160 and the board's own row."""
    longest = "gaps -2147483648 lost 4294967295 wait -2147483648 cushion 4294967295 rssi -128"
    err = "type -2147483648 tls 0xffffffff mbedtls -0xffffffff errno -2147483648"
    assert len(longest) + 2 + min(len(err), 95) < 160
    assert _define_in("sandy_events.c", "EVENT_DETAIL") == robot_events._DETAIL_MAX
    flush = _fn(_src("sandy_events.c"), "void events_flush(")
    assert "char json[512];" in flush   # an escaped 160 (321) and the fields around it


def _define_in(name: str, define: str) -> int:
    m = re.search(rf"^#define {define}\s+(\d+)", _src(name), re.M)
    assert m, define
    return int(m.group(1))

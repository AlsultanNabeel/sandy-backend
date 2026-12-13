"""The robot keeps up to five Wi-Fi networks, not one (13 Dec 2026: a new network replaced the
old, so a board carried back home had forgotten it). Each one proven by a switch goes first;
on boot and after a drop they are tried last joined first. The old single network's keys are
slot 0, so a stored network is kept as it is. These checks read the sources."""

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


def test_five_networks_and_the_old_keys_are_the_first():
    assert re.search(r"#define WIFI_NETS_MAX 5\b", _src("include/sandy_wifi.h"))
    w = _src("sandy_wifi.c")
    assert "static wifi_net_t s_nets[WIFI_NETS_MAX];" in w
    keys = _fn(w, "static void slot_keys(")
    # Slot 0 is the old "ssid"/"pass": the stored network needs no migration and an older
    # image rolled back to still joins the last one that worked.
    assert "if (i == 0)" in keys and "strcpy(ks, K_SSID)" in keys and "strcpy(kp, K_PASS)" in keys
    assert '#define K_SSID    "ssid"' in w and '#define K_PASS    "pass"' in w


def test_boot_reads_every_slot_and_starts_with_the_first():
    load = _fn(_src("sandy_wifi.c"), "static void _load_creds(")
    loop = load[load.index("for (int i = 0; i < WIFI_NETS_MAX; i++)"):]
    assert "if (n->ssid[0]) s_net_count++;" in loop
    assert 'snprintf(s_ssid, sizeof(s_ssid), "%s", s_nets[0].ssid);' in loop
    # Nothing saved: the built-in network is still the fallback.
    assert load.index("identity()->wifi_ssid") < load.index("nvs_open(")


def test_a_proven_switch_goes_first_and_keeps_the_others():
    switch = _fn(_src("sandy_wifi.c"), "wifi_switch_result_t wifi_sandy_switch(")
    saved = switch[switch.index("if (ok) {\n            // Kept first"):]
    assert "strcmp(s_nets[at].ssid, ssid)" in saved          # same name: its new password
    assert saved.index("nets_to_front(at, ssid, pass)") < saved.index("nets_save(h)")
    # Saved only once the server answered through it.
    assert switch.index("reach_probe()") < switch.index("nets_to_front(")
    front = _fn(_src("sandy_wifi.c"), "static void nets_to_front(")
    assert "s_net_count < WIFI_NETS_MAX" in front and "WIFI_NETS_MAX - 1" in front
    assert "memmove(&s_nets[1], &s_nets[0]" in front


def test_save_erases_the_slots_past_the_list():
    save = _fn(_src("sandy_wifi.c"), "static esp_err_t nets_save(")
    assert "nvs_set_str(h, ks, s_nets[i].ssid)" in save
    assert "nvs_erase_key(h, ks)" in save and "nvs_erase_key(h, kp)" in save


def test_the_retry_loop_tries_each_saved_network_in_turn():
    retry = _fn(_src("sandy_wifi.c"), "static void _retry_task(")
    # A blip retries the same network first, then the list in turn.
    plain = retry[retry.index("tries++;"):]
    assert plain.index("if (tries > 1) nets_next();") < plain.index("esp_wifi_connect();")
    # In setup mode the saved ones are still tried, each in turn.
    setup = retry[retry.index("provision_is_active()"):retry.index("} else {")]
    assert "nets_next();" in setup
    # Still yields to a switch or a scan before anything.
    assert retry.index("s_switching || s_hold") < retry.index("nets_next()")
    # One network never waits more than a minute for its turn.
    assert "WIFI_RETRY_MAX_MS / n" in retry
    nxt = _fn(_src("sandy_wifi.c"), "static void nets_next(void) {")
    assert "if (s_net_count < 2) return;" in nxt
    assert "(s_net_cur + 1) % s_net_count" in nxt and "apply_config(s_ssid, s_pass)" in nxt


def test_the_network_joined_goes_first_but_not_during_a_switch():
    w = _src("sandy_wifi.c")
    retry = _fn(w, "static void _retry_task(")
    up = retry[:retry.index("} else if (s_switching || s_hold)")]
    assert "nets_promote_current();" in up
    promote = _fn(w, "static void nets_promote_current(void) {")
    assert "s_switching ||" in promote and "s_net_cur == 0" in promote
    assert "nets_save(h)" in promote and "nvs_commit(h)" in promote


def test_absent_networks_do_not_clear_a_refused_password():
    handler = _fn(_src("sandy_wifi.c"), "static void _handler(")
    assert "reason == WIFI_REASON_NO_AP_FOUND && s_net_count <= 1" in handler


def test_the_list_is_locked_and_the_factory_reset_still_erases_it():
    w = _src("sandy_wifi.c")
    assert "s_nets_mx = xSemaphoreCreateMutex();" in _fn(w, "esp_err_t wifi_sandy_start(")
    assert "nvs_flash_erase()" in _fn(w, "void wifi_sandy_factory_reset(")

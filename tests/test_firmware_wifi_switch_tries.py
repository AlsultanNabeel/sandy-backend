"""Moving to another network (`wifi_sandy_switch`), compiled with this machine's compiler and run
against a pretend radio that, like the real driver, tries once for each `esp_wifi_connect`."""
from __future__ import annotations

import ctypes
import shutil
import subprocess
from pathlib import Path

import pytest

MAIN = Path(__file__).resolve().parent.parent / "firmware/brain-core/main"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")

WORLD = r"""
#include "sandy_wifi.h"
#include <stdint.h>
#include <stdio.h>
#include <string.h>
typedef const char *esp_event_base_t;
typedef int nvs_handle_t;
typedef struct { uint8_t reason; int8_t rssi; } wifi_event_sta_disconnected_t;
typedef struct { struct { int ip; } ip_info; } ip_event_got_ip_t;
typedef struct { struct { uint8_t ssid[32], password[64]; struct { int authmode; } threshold;
                          struct { bool capable; } pmf_cfg; } sta; } wifi_config_t;
typedef enum { REACH_FAIL, REACH_OK, REACH_BUSY, REACH_UNSET } reach_t;
enum { WIFI_EVENT_STA_START = 1, WIFI_EVENT_STA_DISCONNECTED, IP_EVENT_STA_GOT_IP };
enum { WIFI_REASON_AUTH_EXPIRE = 2, WIFI_REASON_ASSOC_LEAVE = 8, WIFI_REASON_MIC_FAILURE = 14,
       WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT = 15, WIFI_REASON_NO_AP_FOUND = 201,
       WIFI_REASON_AUTH_FAIL = 202, WIFI_REASON_HANDSHAKE_TIMEOUT = 204 };
enum { WIFI_IF_STA, NVS_READWRITE, SANDY_PART_NET, SANDY_ST_OK };
static const char *WIFI_EVENT = "wifi", *IP_EVENT = "ip";
#define WIFI_CONNECTED_BIT 1
#define ESP_LOGI(...) ((void)0)
#define ESP_LOGW(...) ((void)0)
#define ESP_LOGE(...) ((void)0)
#define IPSTR "%d"
#define IP2STR(ip) (*(ip))
#define pdMS_TO_TICKS(ms) (ms)
#define xEventGroupGetBits(g) (bits)
#define xEventGroupSetBits(g, b) (bits |= (b))
#define xEventGroupClearBits(g, b) (bits &= ~(b))
#define xTaskNotifyGive(t) ((void)0)
#define events_add(...) ((void)0)
#define status_set(...) ((void)0)
#define esp_err_to_name(e) ""
#define auth_threshold(p) 0
#define nvs_open(...) ESP_OK
#define nvs_commit(h) ESP_OK
#define nvs_close(h) ((void)(h))
#define nets_save(h) ESP_OK
#define nets_lock() ((void)0)
#define nets_unlock() ((void)0)
#define nets_to_front(...) ((void)0)
#define reach_probe() REACH_OK
#define reach_last_ms() 0
#define esp_timer_get_time() (clock_ms * 1000)
static int bits, s_eg, s_retry_task = 1;
static char s_ip[16];
static struct { char ssid[33]; } s_nets[1];
static char s_ssid[33] = "Home", s_pass[65] = "old-password";
static long long clock_ms, answer_at;
static int answers[16], n_answers, tries;
static void set_wifi_field(uint8_t *d, size_t c, const char *s) { strncpy((char *)d, s, c); }
static void _handler(void *arg, esp_event_base_t base, int32_t id, void *data);
static int esp_wifi_set_config(int i, void *c) { (void)i; (void)c; return 0; }
static void esp_wifi_disconnect(void) {
    wifi_event_sta_disconnected_t e = { WIFI_REASON_ASSOC_LEAVE, -50 };
    _handler(0, WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, &e);
}
static void esp_wifi_connect(void) { if (!answer_at) answer_at = clock_ms + 3000; }
static void vTaskDelay(int ms) {
    clock_ms += ms;
    if (!answer_at || clock_ms < answer_at) return;
    answer_at = 0;
    const int a = answers[tries < n_answers ? tries : n_answers - 1];
    tries++;
    if (a == 0) {
        ip_event_got_ip_t ip = { { 7 } };
        _handler(0, IP_EVENT, IP_EVENT_STA_GOT_IP, &ip);
        return;
    }
    wifi_event_sta_disconnected_t e = { (uint8_t)a, -50 };
    _handler(0, WIFI_EVENT, WIFI_EVENT_STA_DISCONNECTED, &e);
}
const char *wifi_sandy_ip(void) { return s_ip; }
bool wifi_sandy_is_connected(void) { return bits & WIFI_CONNECTED_BIT; }
"""

RUN = r"""
int run(const int *a, int n) {
    memcpy(answers, a, (size_t)n * sizeof(int));
    n_answers = n;
    clock_ms = answer_at = tries = 0;
    s_bad_pass_count = 0;
    bits = WIFI_CONNECTED_BIT;
    return wifi_sandy_switch("Cafe", "new-password");
}
"""

OK, FAILED, BAD_PASSWORD = 0, 1, 4
JOINED, NOT_FOUND, REFUSED = 0, 201, 15


def _between(src: str, start: str, end: str) -> str:
    at = src.index(start)
    return src[at:src.index(end, at)]


@pytest.fixture(scope="module")
def switch(tmp_path_factory):
    if not CC:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("wifi_switch")
    (d / "esp_err.h").write_text("#pragma once\ntypedef int esp_err_t;\n#define ESP_OK 0\n")
    src = (MAIN / "sandy_wifi.c").read_text(encoding="utf-8")
    code = "\n".join([
        WORLD,
        _between(src, "#define WIFI_BAD_PASS_AFTER", "static EventGroupHandle_t"),
        _between(src, "static volatile bool s_switching;", "static void nets_next"),
        _between(src, "#define WIFI_BAD_PASS_MIN_RSSI", "// Retries forever while down"),
        _between(src, "#define WIFI_OLD_WORDS_MS", "esp_err_t wifi_sandy_start"),
        RUN,
    ])
    (d / "glue.c").write_text(code, encoding="utf-8")
    subprocess.run([CC, "-std=gnu11", "-Wall", "-Werror", "-Wno-unused", "-shared", "-fPIC",
                    f"-I{d}", f"-I{MAIN / 'include'}", str(d / "glue.c"),
                    "-o", str(d / "s.so")], check=True)
    lib = ctypes.CDLL(str(d / "s.so"))
    return lambda *answers: lib.run((ctypes.c_int * len(answers))(*answers), len(answers))


def test_a_wrong_password_is_called_a_wrong_password(switch):
    """The setup page said «could not reach that network» for it: one try was made, and one
    refusal alone is not counted as a wrong password."""
    assert switch(REFUSED) == BAD_PASSWORD


def test_a_router_missed_by_the_first_scan_is_tried_again(switch):
    assert switch(NOT_FOUND, NOT_FOUND, JOINED) == OK


def test_a_network_that_is_not_there_still_ends_at_the_window(switch):
    assert switch(NOT_FOUND) == FAILED


def test_a_good_password_joins_at_once(switch):
    assert switch(JOINED) == OK

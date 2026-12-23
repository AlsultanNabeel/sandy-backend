"""When an update's trial passes, fails or waits, and which versions are newer
(`sandy_ota_rules.c`), compiled with this machine's compiler and run (F2-01, F2-02, F2-11)."""
from __future__ import annotations

import ctypes
import shutil
import subprocess
from pathlib import Path

import pytest

MAIN = Path(__file__).resolve().parent.parent / "firmware/brain-core/main"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
WAIT, ASK, CONFIRM, NO_NETWORK, NO_SERVER = range(5)

GLUE = r"""
#include "sandy_ota_rules.h"
int buried(int failed, int cuts) {
    ota_strikes_t s = {0};
    for (int i = 0; i < failed; i++) ota_strike(&s, false);
    for (int i = 0; i < cuts; i++) ota_strike(&s, true);
    return ota_buried(&s);
}
int look(int call, int radio, int connected, int ever_up, int heard, long long up_ms,
         long long trial_ms) {
    trial_look_t l = { call, radio, connected, ever_up, heard, up_ms, trial_ms };
    trial_limits_t t = { 120000, 60000, 600000 };
    return ota_trial(&l, &t);
}
"""


@pytest.fixture(scope="module")
def rules(tmp_path_factory):
    if not CC:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("ota")
    (d / "glue.c").write_text(GLUE)
    subprocess.run([CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-shared", "-fPIC",
                    f"-I{MAIN / 'include'}", str(d / "glue.c"), str(MAIN / "sandy_ota_rules.c"),
                    "-o", str(d / "ota.so")], check=True)
    return ctypes.CDLL(str(d / "ota.so"))


def _look(rules, call=0, radio=0, connected=1, ever_up=1, heard=0, up=0, trial=0):
    return rules.look(call, radio, connected, ever_up, heard, ctypes.c_longlong(up),
                      ctypes.c_longlong(trial))


def test_a_power_cut_is_not_a_failure_but_not_without_end(rules):
    assert not rules.buried(1, 0) and rules.buried(2, 0)
    assert not rules.buried(0, 2), "two power cuts buried a good release"
    assert not rules.buried(1, 5) and rules.buried(0, 6)
    assert rules.buried(0, 300)          # the count stops at its end, it does not start again


def test_the_radio_never_gets_the_image_rolled_back(rules):
    hours = 3 * 3600 * 1000
    assert _look(rules, radio=1, up=hours, trial=hours) == WAIT
    assert _look(rules, radio=1, connected=0, ever_up=0, trial=hours) == WAIT
    assert _look(rules, radio=1, heard=1, up=59_000) == WAIT
    assert _look(rules, radio=1, heard=1, up=60_000) == CONFIRM


def test_a_call_waits_whatever_the_clock_says(rules):
    assert _look(rules, call=1, heard=1, up=10**9, trial=10**9) == WAIT


def test_the_trial_alone(rules):
    assert _look(rules, connected=0, ever_up=0, trial=119_000) == WAIT
    assert _look(rules, connected=0, ever_up=0, trial=121_000) == NO_NETWORK
    assert _look(rules, connected=0, ever_up=1, trial=121_000) == WAIT    # the router blinked
    assert _look(rules, up=59_000, trial=70_000) == WAIT
    assert _look(rules, up=60_000, trial=70_000) == ASK
    assert _look(rules, up=700_000, trial=781_000) == NO_SERVER
    assert _look(rules, connected=0, ever_up=1, trial=781_000) == NO_SERVER


@pytest.mark.parametrize("a, b, want", [
    ("0.10.0", "0.9.9", 1), ("0.13.23", "0.13.23", 0), ("0.13.22", "0.13.23", -1),
    ("1", "1.0.1", -1), ("0.13.24", "0.13.23", 1)])
def test_versions(rules, a, b, want):
    got = rules.version_cmp(a.encode(), b.encode())
    assert (got > 0) - (got < 0) == want


def _src(name):
    return (MAIN / name).read_text(encoding="utf-8")


def test_the_old_image_says_how_the_trial_ended():
    src = _src("sandy_ota.c")
    body = src[src.index("static void ota_nvs_check_last_try("):src.index("static void ota_confirmed(")]
    assert "ESP_RST_POWERON" in body and "ESP_RST_BROWNOUT" in body
    assert 'events_add("update"' in body


def test_a_dev_upload_ends_when_its_sender_is_gone_and_an_old_release_is_refused():
    src = _src("sandy_remote.c")
    assert "HTTPD_SOCK_ERR_TIMEOUT) continue" not in src and "UPLOAD_QUIET_MAX" in src
    body = src[src.index("static esp_err_t update_write(httpd_req_t *req) {"):]
    assert body.index("version_cmp(version, SANDY_FW_VERSION) < 0") < body.index("esp_ota_begin(")


def test_the_echo_probe_is_only_in_a_build_that_asks_for_it():
    src = _src("sandy_remote.c")
    at = src.index("echo_probe_register(s_http)")
    assert src[:at].rstrip().endswith("#if ENABLE_ECHO_PROBE")
    assert "#if ENABLE_REMOTE && defined(SANDY_ECHO_PROBE)" in _src("include/config.h")


def test_a_build_with_old_options_is_not_published():
    """F2-10: a leftover sdkconfig shipped old options with nothing checking."""
    import importlib.util
    path = MAIN.parents[2] / "scripts/publish_firmware.py"
    spec = importlib.util.spec_from_file_location("publish_firmware_x", path)
    pf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pf)
    built = 'set(CONFIG_A "y")\nset(CONFIG_NAME "partitions.csv")\nset(CONFIG_OFF "")\n'
    asked = '# CONFIG_X=y\nCONFIG_A=y\nCONFIG_NAME="partitions.csv"\nCONFIG_OFF=n\nCONFIG_GONE=n\n'
    assert pf.stale_options(asked, built) == []
    assert pf.stale_options(asked + "CONFIG_NEW=y\nCONFIG_A=n\n", built) == ["CONFIG_NEW", "CONFIG_A"]

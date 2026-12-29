"""The robot's settings through an update and a return: `sandy_nvs.c`'s opening of the stores,
compiled with this machine's compiler over a pretend flash that, like ESP-IDF, takes a store
opened the wrong way for a full one (which is then erased).

0.13.25 opened its store with `nvs_flash_init()`, which in a build without NVS encryption is
`nvs_flash_init_partition("nvs")` and nothing else."""
from __future__ import annotations

import ctypes
import shutil
import subprocess
from pathlib import Path

import pytest

MAIN = Path(__file__).resolve().parent.parent / "firmware/brain-core/main"
CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
PLAIN, LOCKED = 0, 1

WORLD = r"""
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
typedef int esp_err_t;
typedef struct { uint8_t eky[32], tky[32]; } nvs_sec_cfg_t;
enum { ESP_OK, ESP_FAIL, ESP_ERR_NVS_NO_FREE_PAGES, ESP_ERR_NVS_NEW_VERSION_FOUND };
enum { EFUSE_BLK_KEY5 = 9, HMAC_KEY5 = 5 };
enum { ESP_EFUSE_KEY_PURPOSE_USER, ESP_EFUSE_KEY_PURPOSE_HMAC_UP = 8 };
enum { SANDY_PART_SETTINGS, SANDY_ST_SETTINGS_OFF };
#define NVS_DEFAULT_PART_NAME "nvs"
#define TAG ""
#define ESP_LOGE(...) ((void)0)
#define esp_err_to_name(e) ""
#define mbedtls_platform_zeroize(p, n) memset(p, 0, n)
#define xSemaphoreCreateMutex() 1
#define xTaskCreate(...) ((void)0)
#define status_set(part, status) (off = true)
static int s_slots_lock;
static bool s_wiped, off;
static int purpose, written, how, broken;     // how: the way the store was written (PLAIN, LOCKED)

static int esp_efuse_get_key_purpose(int block) { return block == EFUSE_BLK_KEY5 ? purpose : 0; }
static esp_err_t esp_hmac_calculate(int key, const void *in, size_t n, uint8_t *out) {
    (void)key; memcpy(out, in, n); return ESP_OK;
}
static esp_err_t opened(int as) {
    if (broken) return ESP_FAIL;
    if (!written) how = as;
    return how == as ? ESP_OK : ESP_ERR_NVS_NO_FREE_PAGES;
}
static esp_err_t nvs_flash_init_partition(const char *p) { (void)p; return opened(0); }
static esp_err_t nvs_flash_secure_init_partition(const char *p, nvs_sec_cfg_t *c) {
    (void)p; (void)c; return opened(1);
}
static esp_err_t nvs_flash_erase(void) { written = 0; return ESP_OK; }
"""

ASK = r"""
void board(int locked) { purpose = locked ? ESP_EFUSE_KEY_PURPOSE_HMAC_UP : ESP_EFUSE_KEY_PURPOSE_USER;
                         written = broken = 0; s_wiped = off = false; }
void save(void) { written++; }
void break_flash(void) { broken = 1; }
int settings(void) { return written; }
int start(void) { return nvs_sandy_init(); }
int start_0_13_25(void) { return nvs_flash_init_partition(NVS_DEFAULT_PART_NAME); }
int wiped(void) { return s_wiped; }
int running_on_defaults(void) { return off; }
int written_as(void) { return how; }
"""


@pytest.fixture(scope="module")
def robot(tmp_path_factory):
    if CC is None:
        pytest.skip("no C compiler")
    text = (MAIN / "sandy_nvs.c").read_text(encoding="utf-8")
    opening = text[text.index("// ── Opening a store ──"):text.index("esp_err_t nvs_load_servo_angle")]
    d = tmp_path_factory.mktemp("settings")
    (d / "settings.c").write_text(WORLD + opening + ASK, encoding="utf-8")
    subprocess.run([CC, "-std=gnu17", "-Wall", "-Werror", "-shared", "-fPIC", str(d / "settings.c"),
                    "-o", str(d / "settings.so")], check=True)
    return ctypes.CDLL(str(d / "settings.so"))


def test_a_robot_in_use_keeps_its_settings_through_an_update_and_a_return(robot):
    robot.board(0)
    assert robot.start_0_13_25() == 0
    robot.save()
    assert robot.start() == 0 and robot.settings() == 1 and not robot.wiped()    # the update
    robot.save()                                                                 # what it adds
    assert robot.start_0_13_25() == 0 and robot.settings() == 2                  # and back
    assert robot.start() == 0 and robot.settings() == 2
    assert robot.written_as() == PLAIN and not robot.running_on_defaults()


def test_a_store_that_does_not_open_is_left_as_it_is(robot):
    robot.board(0)
    robot.save()
    robot.break_flash()
    assert robot.start() != 0
    assert robot.settings() == 1 and not robot.wiped() and robot.running_on_defaults()


def test_only_a_locked_board_has_locked_settings(robot):
    robot.board(1)
    assert robot.start() == 0 and robot.written_as() == LOCKED
    robot.save()
    assert robot.start() == 0 and robot.settings() == 1 and not robot.wiped()

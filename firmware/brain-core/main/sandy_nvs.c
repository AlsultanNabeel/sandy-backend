#include "sandy_nvs.h"
#include <string.h>
#include "nvs_flash.h"
#include "nvs.h"
#include "esp_efuse.h"
#include "esp_hmac.h"
#include "esp_log.h"
#include "mbedtls/platform_util.h"   // zeroize key bytes
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/semphr.h"
#include "config.h"
#include "sandy_status.h"

static const char *TAG      = "nvs";
static const char *NVS_NS   = "sandy";
static const char *KEY_SERVO = "servo_pos";

// ── Deferred writes (see sandy_nvs.h) ──

#define DEFER_SLOTS      8       // more keys than this project has settings
#define DEFER_QUIET_MS   4000    // stillness required before writing
#define DEFER_TICK_MS    500

typedef struct {
    const char     *ns;          // namespace; string literal, never freed
    const char     *key;         // caller's string literal; never freed
    nvs_val_kind_t  kind;
    int32_t         value;
    int64_t         changed_ms;
    bool            pending;
} defer_slot_t;

static defer_slot_t      s_slots[DEFER_SLOTS];
static bool              s_wiped;

bool nvs_sandy_wiped(void) { return s_wiped; }

void nvs_sandy_usage(int *used, int *total) {
    nvs_stats_t st;
    if (nvs_get_stats(NULL, &st) == ESP_OK) {
        *used = (int)st.used_entries;
        *total = (int)st.total_entries;
    } else {
        *used = *total = -1;
    }
}
static SemaphoreHandle_t s_slots_lock;

static int64_t now_ms(void) { return esp_timer_get_time() / 1000; }

// Skip identical values: re-saving the same value still erases a sector.
static void flush_slot(defer_slot_t *sl) {
    nvs_handle_t h;
    if (nvs_open(sl->ns, NVS_READWRITE, &h) != ESP_OK) return;

    bool same = false;
    if (sl->kind == NVS_VAL_U8) {
        uint8_t cur;
        same = (nvs_get_u8(h, sl->key, &cur) == ESP_OK && cur == (uint8_t)sl->value);
    } else {
        int32_t cur;
        same = (nvs_get_i32(h, sl->key, &cur) == ESP_OK && cur == sl->value);
    }

    if (!same) {
        esp_err_t err = (sl->kind == NVS_VAL_U8)
            ? nvs_set_u8(h, sl->key, (uint8_t)sl->value)
            : nvs_set_i32(h, sl->key, sl->value);
        if (err == ESP_OK) err = nvs_commit(h);
        if (err != ESP_OK) ESP_LOGW(TAG, "save %s/%s failed: %s", sl->ns, sl->key, esp_err_to_name(err));
        else               ESP_LOGD(TAG, "saved %s/%s = %d", sl->ns, sl->key, (int)sl->value);
    }
    nvs_close(h);
}

static void defer_task(void *arg) {
    (void)arg;
    for (;;) {
        vTaskDelay(pdMS_TO_TICKS(DEFER_TICK_MS));
        for (int i = 0; i < DEFER_SLOTS; i++) {
            // Copy under the lock, commit outside it (commits can take hundreds of ms).
            defer_slot_t copy;
            if (xSemaphoreTake(s_slots_lock, pdMS_TO_TICKS(100)) != pdTRUE) break;
            bool due = s_slots[i].pending &&
                       (now_ms() - s_slots[i].changed_ms) > DEFER_QUIET_MS;
            if (due) { copy = s_slots[i]; s_slots[i].pending = false; }
            xSemaphoreGive(s_slots_lock);
            if (due) flush_slot(&copy);
        }
    }
}

void nvs_save_deferred(const char *ns, const char *key,
                       nvs_val_kind_t kind, int32_t value) {
    if (!ns || !key || !s_slots_lock) return;
    if (xSemaphoreTake(s_slots_lock, pdMS_TO_TICKS(50)) != pdTRUE) return;
    int free_slot = -1;
    for (int i = 0; i < DEFER_SLOTS; i++) {
        if (s_slots[i].key && strcmp(s_slots[i].key, key) == 0 &&
            strcmp(s_slots[i].ns, ns) == 0) {
            // Replace and restart the quiet period: a slider drag becomes one write.
            s_slots[i].value = value;
            s_slots[i].kind  = kind;
            s_slots[i].changed_ms = now_ms();
            s_slots[i].pending = true;
            xSemaphoreGive(s_slots_lock);
            return;
        }
        if (!s_slots[i].key && free_slot < 0) free_slot = i;
    }
    if (free_slot >= 0) {
        s_slots[free_slot] = (defer_slot_t){ ns, key, kind, value, now_ms(), true };
    } else {
        ESP_LOGW(TAG, "no deferred slot for %s/%s — setting will not persist", ns, key);
    }
    xSemaphoreGive(s_slots_lock);
}

void nvs_flush_deferred(void) {
    if (!s_slots_lock) return;
    for (int i = 0; i < DEFER_SLOTS; i++) {
        defer_slot_t copy;
        if (xSemaphoreTake(s_slots_lock, pdMS_TO_TICKS(100)) != pdTRUE) return;
        bool due = s_slots[i].pending;
        if (due) { copy = s_slots[i]; s_slots[i].pending = false; }
        xSemaphoreGive(s_slots_lock);
        if (due) flush_slot(&copy);
    }
}

// ── Opening a store ──
// A board prepared for sale (scripts/provision_brain.py --seal) has a key in this eFuse block
// that only its HMAC peripheral can use, and its stores are encrypted with what comes out of
// it. Any other board has nothing there and its stores are plain. This only ever looks: no
// code in the image writes an eFuse, so an update can never seal a board. ESP-IDF's own
// nvs_flash_init() is not used for the same reason: it makes the key when it finds none.
#define STORE_KEY_BLOCK  EFUSE_BLK_KEY5
#define STORE_KEY_HMAC   HMAC_KEY5

// The same derivation as ESP-IDF's HMAC scheme, which nvs_partition_gen follows too.
static esp_err_t store_keys(nvs_sec_cfg_t *cfg) {
    uint32_t seed[8];
    for (int i = 0; i < 8; i++) seed[i] = 0xAEBE5A5A;
    esp_err_t e = esp_hmac_calculate(STORE_KEY_HMAC, seed, sizeof(seed), cfg->eky);
    for (int i = 0; i < 8; i++) seed[i] = 0xCEDEA5A5;
    if (e == ESP_OK) e = esp_hmac_calculate(STORE_KEY_HMAC, seed, sizeof(seed), cfg->tky);
    return e;
}

esp_err_t nvs_sandy_open_store(const char *partition) {
    if (esp_efuse_get_key_purpose(STORE_KEY_BLOCK) != ESP_EFUSE_KEY_PURPOSE_HMAC_UP) {
        return nvs_flash_init_partition(partition);
    }
    nvs_sec_cfg_t cfg;
    esp_err_t e = store_keys(&cfg);
    if (e == ESP_OK) e = nvs_flash_secure_init_partition(partition, &cfg);
    mbedtls_platform_zeroize(&cfg, sizeof(cfg));
    return e;
}

esp_err_t nvs_sandy_init(void) {
    esp_err_t err = nvs_sandy_open_store(NVS_DEFAULT_PART_NAME);
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        // Everything stored goes: said loudly, and in every heartbeat of this boot.
        ESP_LOGE(TAG, "settings store %s — ERASING it: Wi-Fi, keys and settings are lost",
                 err == ESP_ERR_NVS_NO_FREE_PAGES ? "full" : "from a newer format");
        s_wiped = true;
        err = nvs_flash_erase();
        if (err == ESP_OK) err = nvs_sandy_open_store(NVS_DEFAULT_PART_NAME);
    }
    if (err != ESP_OK) {
        // Run on defaults rather than halt: every reader already treats a failed open as unset.
        ESP_LOGE(TAG, "settings store unavailable (%s) — running on defaults", esp_err_to_name(err));
        status_set(SANDY_PART_SETTINGS, SANDY_ST_SETTINGS_OFF);
        return err;
    }
    s_slots_lock = xSemaphoreCreateMutex();
    // Small stack in internal RAM; it can't be PSRAM because nvs_commit runs with the
    // cache disabled. Lowest priority: late settings cost nothing.
    xTaskCreate(defer_task, "nvs_defer", 2560, NULL, 1, NULL);
    return err;
}

esp_err_t nvs_load_servo_angle(uint8_t *out_angle) {
    nvs_handle_t h;
    esp_err_t err = nvs_open(NVS_NS, NVS_READONLY, &h);
    if (err != ESP_OK) return err;
    err = nvs_get_u8(h, KEY_SERVO, out_angle);
    nvs_close(h);
    return err;
}

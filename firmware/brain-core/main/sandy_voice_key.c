// This board's own voice key, and what it signs: the hello of the call, the radio and the control
// link, and the check of a signed command from the server.

#include "sandy_voice.h"
#include "sandy_voice_priv.h"
#include "sandy_identity.h"

#include <ctype.h>
#include <stdio.h>
#include <string.h>
#include <sys/time.h>

#include "esp_log.h"
// mbedtls 4 declares mbedtls_md_hmac only to those who ask for its private names.
#define MBEDTLS_DECLARE_PRIVATE_IDENTIFIERS
#include "mbedtls/md.h"
#include "mbedtls/platform_util.h"   // zeroize key bytes
#include "nvs.h"

static const char *TAG = "voice";

// Wall clock: only for the HMAC timestamp.
static int64_t wall_ms(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (int64_t)tv.tv_sec * 1000 + tv.tv_usec / 1000;
}

// ── This board's own voice key ──
// Right after pairing, the server answers a shared-key hello with "device_key";
// it is saved and signs later hellos ("kv":2), after which the shared key is
// refused for this board. "key_unknown" drops it and the board re-enrols.
// Loaded at boot (voice_key_init), safe mode too: a signed erase or Wi-Fi command is checked
// with it. The call's socket and the control link (sandy_link.c) both sign with it and may
// both be handed it, so every touch is under s_key_lock.
#define DEVKEY_NS  "sandy_vkey"
static char s_dev_key[DEVKEY_HEX + 1];   // hex; "" = use the shared key
static SemaphoreHandle_t s_key_lock;

static bool is_hex_key(const char *s) {
    if (strlen(s) != DEVKEY_HEX) return false;
    for (int i = 0; i < DEVKEY_HEX; i++) {
        if (!isxdigit((unsigned char)s[i])) return false;
    }
    return true;
}

void voice_key_init(void) {
    s_key_lock = xSemaphoreCreateMutex();
    configASSERT(s_key_lock);   // at boot, before anything has taken memory
    s_dev_key[0] = '\0';
    nvs_handle_t h;
    if (nvs_open(DEVKEY_NS, NVS_READONLY, &h) == ESP_OK) {
        size_t n = sizeof(s_dev_key);
        if (nvs_get_str(h, "k", s_dev_key, &n) != ESP_OK || !is_hex_key(s_dev_key)) {
            s_dev_key[0] = '\0';
        }
        nvs_close(h);
    }
    ESP_LOGI(TAG, "voice key: %s", s_dev_key[0] ? "own" : "shared (not enrolled yet)");
}

bool voice_key_store(const char *hex) {
    const char *key = hex ? hex : "";
    if (hex && !is_hex_key(hex)) return false;
    xSemaphoreTake(s_key_lock, portMAX_DELAY);
    bool changed = strcmp(key, s_dev_key) != 0;
    if (changed) {
        nvs_handle_t h;
        esp_err_t e = nvs_open(DEVKEY_NS, NVS_READWRITE, &h);
        if (e == ESP_OK) {
            e = *key ? nvs_set_str(h, "k", key) : nvs_erase_key(h, "k");
            if (e == ESP_OK || e == ESP_ERR_NVS_NOT_FOUND) e = nvs_commit(h);
            nvs_close(h);
        }
        if (e == ESP_OK) snprintf(s_dev_key, sizeof(s_dev_key), "%s", key);
        else ESP_LOGE(TAG, "voice key: storing failed (%s)", esp_err_to_name(e));
        changed = e == ESP_OK;
    }
    xSemaphoreGive(s_key_lock);
    if (changed) ESP_LOGW(TAG, "voice key: %s", *key ? "stored this board's own key"
                                                    : "forgotten, will re-enrol");
    return changed;
}

static int hex_nibble(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    c = (char)tolower((unsigned char)c);
    return (c >= 'a' && c <= 'f') ? c - 'a' + 10 : 0;
}

// The raw bytes behind the issued hex, or false while she has only the shared key.
static bool own_key(unsigned char out[DEVKEY_HEX / 2]) {
    xSemaphoreTake(s_key_lock, portMAX_DELAY);
    const bool own = s_dev_key[0] != '\0';
    for (int i = 0; own && i < DEVKEY_HEX / 2; i++) {
        out[i] = (unsigned char)((hex_nibble(s_dev_key[2 * i]) << 4) |
                                 hex_nibble(s_dev_key[2 * i + 1]));
    }
    xSemaphoreGive(s_key_lock);
    return own;
}

// `used_own`: which of the two signed it (may be NULL).
static bool key_hmac(const char *msg, unsigned char out[32], bool *used_own) {
    unsigned char own[DEVKEY_HEX / 2];
    const bool use_own = own_key(own);
    const char *shared = identity()->hmac_key;
    const unsigned char *key = use_own ? own : (const unsigned char *)shared;
    const size_t key_len = use_own ? sizeof(own) : strlen(shared);
    const int hr = key_len ? mbedtls_md_hmac(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
                                             key, key_len, (const unsigned char *)msg,
                                             strlen(msg), out)
                           : -1;
    // Don't leave key bytes on the stack (crash dumps land in flash).
    mbedtls_platform_zeroize(own, sizeof(own));
    if (used_own) *used_own = use_own;
    return hr == 0;
}

bool voice_key_hmac(const char *msg, unsigned char out[32]) {
    return msg && key_hmac(msg, out, NULL);
}

bool voice_verify_signed(const char *msg, const char *mac_hex) {
    if (!msg || !mac_hex || strlen(mac_hex) != 64) return false;
    for (int i = 0; i < 64; i++) {
        if (!isxdigit((unsigned char)mac_hex[i])) return false;
    }
    unsigned char mac[32];
    if (!voice_key_hmac(msg, mac)) return false;
    // Constant time: how far a guess matched must not show in how long it took.
    unsigned char diff = 0;
    for (int i = 0; i < 32; i++) {
        const unsigned char want = (unsigned char)((hex_nibble(mac_hex[2 * i]) << 4) |
                                                   hex_nibble(mac_hex[2 * i + 1]));
        diff |= mac[i] ^ want;
    }
    mbedtls_platform_zeroize(mac, sizeof(mac));
    return diff == 0;
}

int voice_hello(char *out, size_t out_len, const char *more) {
    const int64_t ts = wall_ms();
    char signed_msg[96];
    int n = snprintf(signed_msg, sizeof(signed_msg), "%s%lld", identity()->device_id, ts);
    if (n <= 0 || n >= (int)sizeof(signed_msg)) return -1;
    unsigned char mac[32];
    bool use_own;
    if (!key_hmac(signed_msg, mac, &use_own)) return -1;
    char hex[65];
    for (int i = 0; i < 32; i++) {
        snprintf(hex + i * 2, 3, "%02x", mac[i]);
    }
    mbedtls_platform_zeroize(mac, sizeof(mac));

    const int len = snprintf(out, out_len,
                       "{\"type\":\"hello\",\"device_id\":\"%s\",\"ts\":%lld,\"hmac\":\"%s\"%s%s}",
                       identity()->device_id, ts, hex, use_own ? ",\"kv\":2" : "", more);
    return (len > 0 && len < (int)out_len) ? len : -1;
}

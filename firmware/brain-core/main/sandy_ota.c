#include "sandy_events.h"
#include "sandy_ota.h"
#include "sandy_ota_rules.h"
#include "sandy_clock.h"
#include "sandy_wifi.h"
#include "sandy_status.h"
#include "config.h"

#include "sandy_identity.h"
#include "sandy_voice.h"
#include "sandy_net_busy.h"
#include "sandy_reach.h"
#include "sandy_nvs.h"

#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "nvs.h"

#include "esp_crt_bundle.h"
#include "esp_http_client.h"
#include "esp_ota_ops.h"
#include "esp_system.h"
#include "mbedtls/pk.h"
// Generic md API: IDF 6's mbedtls 4 dropped the legacy `mbedtls/sha256.h`.
#include "mbedtls/md.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "ota";

// Deadline for Wi-Fi to associate before rollback.
#define OTA_HEALTH_TIMEOUT_MS  120000
// Wi-Fi must stay up this long (images that crash the stack later).
#define OTA_HEALTH_STABLE_MS   60000
// Then the update server must answer: an image with broken TLS/HTTP can never update again.
// An internet outage costs one retry, not the release (OTA_FAILED_MAX).
#define OTA_HEALTH_SERVER_MS   (10 * 60 * 1000)
#define OTA_NVS_NS             "sandyota"

static volatile bool s_confirmed;

// ── Remembering what was tried ──
// The version is saved as "trying" before the boot slot is switched, and stays saved until
// that version is confirmed; booting anything else while it is there means the bootloader
// rolled back, so it failed. Stops re-downloading a bad release forever.

// The strikes against `version`; none when the ones kept are another version's.
static ota_strikes_t ota_nvs_strikes(nvs_handle_t h, const char *version) {
    ota_strikes_t s = {0};
    char bad[24] = {0};
    size_t len = sizeof(bad);
    if (nvs_get_str(h, "bad", bad, &len) == ESP_OK && strcmp(bad, version) == 0) {
        nvs_get_u8(h, "bad_n", &s.failed);
        nvs_get_u8(h, "bad_pw", &s.power_cuts);
    }
    return s;
}

static bool ota_nvs_note_trying(const char *version) {
    nvs_handle_t h;
    if (nvs_open(OTA_NVS_NS, NVS_READWRITE, &h) != ESP_OK) return false;
    bool ok = nvs_set_str(h, "trying", version) == ESP_OK && nvs_commit(h) == ESP_OK;
    nvs_close(h);
    if (!ok) ESP_LOGW(TAG, "could not note the version being tried");
    return ok;
}

// Drops the note of `version` on trial: it was confirmed, or never switched to.
static void ota_nvs_drop_trying(const char *version) {
    nvs_handle_t h;
    if (nvs_open(OTA_NVS_NS, NVS_READWRITE, &h) != ESP_OK) return;
    char trying[24] = {0};
    size_t len = sizeof(trying);
    if (nvs_get_str(h, "trying", trying, &len) == ESP_OK && strcmp(trying, version) == 0) {
        nvs_erase_key(h, "trying");
        if (nvs_commit(h) != ESP_OK) ESP_LOGW(TAG, "could not clear the trial note");
    }
    nvs_close(h);
}

// A note naming another version: that one was switched to and the bootloader came back here.
// The note of this version itself is left for the trial (ota_confirmed) to clear.
static void ota_nvs_check_last_try(void) {
    nvs_handle_t h;
    if (nvs_open(OTA_NVS_NS, NVS_READWRITE, &h) != ESP_OK) return;
    char trying[24] = {0};
    size_t len = sizeof(trying);
    if (nvs_get_str(h, "trying", trying, &len) == ESP_OK && trying[0] &&
        strcmp(trying, SANDY_FW_VERSION) != 0) {
        // The bootloader comes back here at the first restart of an image on trial, whatever
        // the restart was: with the power gone it says nothing sure about the image.
        const esp_reset_reason_t why = esp_reset_reason();
        const bool power_cut = why == ESP_RST_POWERON || why == ESP_RST_BROWNOUT;
        ota_strikes_t s = ota_nvs_strikes(h, trying);
        ota_strike(&s, power_cut);
        nvs_set_str(h, "bad", trying);
        nvs_set_u8(h, "bad_n", s.failed);
        nvs_set_u8(h, "bad_pw", s.power_cuts);
        ESP_LOGE(TAG, "update %s did not pass its trial (%s; failed %u, power cuts %u), back on %s",
                 trying, power_cut ? "the power went" : "its own restart",
                 (unsigned)s.failed, (unsigned)s.power_cuts, SANDY_FW_VERSION);
        events_add("update", ota_buried(&s) ? "buried" : power_cut ? "power_cut" : "rolled_back",
                   trying);
        nvs_erase_key(h, "trying");
        if (nvs_commit(h) != ESP_OK) ESP_LOGW(TAG, "could not record the trial");
    }
    nvs_close(h);
}

// This image is good: updates may run, and its trial note goes.
static void ota_confirmed(void) {
    s_confirmed = true;
    ota_nvs_drop_trying(SANDY_FW_VERSION);
}

static bool ota_version_is_bad(const char *version) {
    nvs_handle_t h;
    if (nvs_open(OTA_NVS_NS, NVS_READONLY, &h) != ESP_OK) return false;
    const ota_strikes_t s = ota_nvs_strikes(h, version);
    nvs_close(h);
    return ota_buried(&s);
}

static bool ota_server_answers(void);

esp_err_t ota_init(void) {
    const esp_partition_t *p = esp_ota_get_running_partition();
    ESP_LOGI(TAG, "running: %s @ 0x%lx", p->label, p->address);
    ota_nvs_check_last_try();
    return ESP_OK;
}

#if ENABLE_WIFI
static void _roll_back(const char *why) {
    ESP_LOGE(TAG, "%s — rolling back to the previous image", why);
    vTaskDelay(pdMS_TO_TICKS(1500));   // let the face and the log land
    nvs_flush_deferred();   // a volume or neck change of the last seconds stays
    esp_ota_mark_app_invalid_rollback_and_reboot();
    // No previous image (first flash): carry on.
    ESP_LOGW(TAG, "no previous image to roll back to — staying put");
}

// Trial: Wi-Fi up, stable for a minute, then the update server answers; each step has a deadline
// (`ota_trial`). A call or the radio holds the network, so the server cannot be asked: that time
// is not counted, and nothing rolls back meanwhile (it would cut her off mid-sentence).
static void _health_task(void *arg) {
    (void)arg;
    const trial_limits_t limits = { OTA_HEALTH_TIMEOUT_MS, OTA_HEALTH_STABLE_MS,
                                    OTA_HEALTH_SERVER_MS };
    const int64_t start = esp_timer_get_time() / 1000;
    int64_t last = start, held_ms = 0, up_since = 0;
    trial_look_t l = {0};

    for (;;) {
        const int64_t now = esp_timer_get_time() / 1000;
        const net_owner_t owner = net_owner();
        l.call = owner == NET_OWNER_VOICE;
        l.radio = owner == NET_OWNER_RADIO;
        if (l.call || l.radio) held_ms += now - last;
        last = now;
        l.connected = wifi_sandy_is_connected();
        if (!l.connected) up_since = 0;
        else if (!up_since) up_since = now;
        l.ever_up = l.ever_up || l.connected;
        l.up_ms = up_since ? now - up_since : 0;
        l.heard = reach_last_ms() > 0;
        l.trial_ms = now - start - held_ms;

        trial_t t = ota_trial(&l, &limits);
        if (t == TRIAL_ASK) {
            if (ota_server_answers()) t = TRIAL_CONFIRM;
            else vTaskDelay(pdMS_TO_TICKS(15000));   // one TLS handshake per try
        }
        if (t == TRIAL_CONFIRM) {
            esp_err_t e = esp_ota_mark_app_valid_cancel_rollback();
            if (e == ESP_OK) {
                ota_confirmed();
                ESP_LOGI(TAG, "image confirmed — rollback cancelled");
            } else {
                ESP_LOGW(TAG, "could not confirm image: %s", esp_err_to_name(e));
            }
            break;
        }
        if (t == TRIAL_NO_NETWORK) {
            status_set(SANDY_PART_NET, SANDY_ST_NO_WIFI);
            _roll_back("no network in two minutes");
            break;
        }
        if (t == TRIAL_NO_SERVER) {
            _roll_back("the network never held or the server never answered");
            break;
        }
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
    vTaskDelete(NULL);
}
#endif  // ENABLE_WIFI

void ota_start_health_watch(void) {
    const esp_partition_t *p = esp_ota_get_running_partition();
    esp_ota_img_states_t st;

    if (esp_ota_get_state_partition(p, &st) != ESP_OK) {
        ota_confirmed();   // can't tell; assume fine
        return;
    }
    if (st != ESP_OTA_IMG_PENDING_VERIFY) {
        // Nothing pending: confirmed image, wired flash, or rollback off.
        // Rollback arms on the first OTA update, not after a cable flash.
        ota_confirmed();
        ESP_LOGI(TAG, "image state %d — nothing pending, rollback idle", (int)st);
        return;
    }

#if !ENABLE_WIFI
    // No network in this build: waiting would roll back forever.
    ESP_LOGW(TAG, "no network in this build — confirming image now");
    if (esp_ota_mark_app_valid_cancel_rollback() == ESP_OK) ota_confirmed();
    return;
#else
    ESP_LOGW(TAG, "first boot of a new image — proving it can still be reached");
    // Opens HTTPS, so same stack as an update check.
    if (xTaskCreate(_health_task, "ota_health", 6144, NULL, 3, NULL) != pdPASS) {
        ESP_LOGE(TAG, "no memory for the trial — confirming rather than rolling back blind");
        if (esp_ota_mark_app_valid_cancel_rollback() == ESP_OK) ota_confirmed();
    }
#endif
}

// ── Pulling signed releases from the server ──
// On boot (+1 min) and every few hours, fetch /api/firmware/manifest; for a newer release:
//   1. verify its ECDSA P-256 signature with fw_pubkey.pem;
//   2. stream the image into the idle slot, hashing;
//   3. refuse unless size and SHA-256 match the signed values;
//   4. switch and restart (the health watch rolls back unreachable images).
// Signed message: "sandy-fw|<version>|<size>|<sha256>" (scripts/publish_firmware.py). Never a downgrade.

extern const char fw_pubkey_pem_start[] asm("_binary_fw_pubkey_pem_start");
extern const char fw_pubkey_pem_end[]   asm("_binary_fw_pubkey_pem_end");

#define OTA_FIRST_CHECK_MS   (60 * 1000)
#define OTA_PERIOD_MS        (6LL * 60 * 60 * 1000)
// Retry a skipped check (offline, voice busy) this soon.
#define OTA_RETRY_MS         (5LL * 60 * 1000)
// A failed download or install comes back in minutes, doubling, not after six hours.
#define OTA_FAIL_RETRY_MAX_MS (60LL * 60 * 1000)
// Below this the download crawls and dies halfway: wait for a better moment.
#define OTA_MIN_RSSI         (-80)
// ~400 bytes today; headroom so it never truncates.
#define OTA_MANIFEST_MAX     2048
#define OTA_BUF              4096

static esp_timer_handle_t s_ota_timer;
static int64_t            s_fail_retry_ms;   // 0 = last check did not fail

typedef enum {
    OTA_DONE,      // nothing to do (current, not newer, a known-bad or unsigned release)
    OTA_RETRY,     // try again in minutes: unreachable, cut short, not installed, weak signal
} ota_result_t;

static void ota_retry_in(int64_t ms) {
    if (!s_ota_timer) return;
    esp_timer_stop(s_ota_timer);   // stopping an unarmed timer fails harmlessly
    esp_timer_start_once(s_ota_timer, ms * 1000);
}
// Timer and link tasks both start checks; atomic so only one downloads.
static atomic_bool        s_ota_running;
// The owner asked for this check to install even on a weak signal (`ota_check_now`). Taken
// by the check that runs, so a retry it schedules waits for a better moment as usual.
static atomic_bool        s_ota_force;

static bool json_str(const char *js, const char *key, char *out, size_t cap) {
    char pat[32];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(js, pat);
    if (!p) return false;
    p = strchr(p + strlen(pat), ':');
    if (!p) return false;
    while (*++p == ' ') {}
    if (*p != '"') return false;
    p++;
    size_t j = 0;
    while (*p && *p != '"' && j + 1 < cap) out[j++] = *p++;
    out[j] = '\0';
    return *p == '"' && j > 0;
}

static long json_num(const char *js, const char *key) {
    char pat[32];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(js, pat);
    if (!p || !(p = strchr(p + strlen(pat), ':'))) return -1;
    return strtol(p + 1, NULL, 10);
}

static size_t unhex(const char *hex, unsigned char *out, size_t cap) {
    size_t n = strlen(hex) / 2;
    if (n > cap || strlen(hex) % 2) return 0;
    for (size_t i = 0; i < n; i++) {
        unsigned v;
        if (sscanf(hex + 2 * i, "%2x", &v) != 1) return 0;
        out[i] = (unsigned char)v;
    }
    return n;
}

bool ota_release_signed(const char *version, long size, const char *sha_hex,
                        const char *sig_hex) {
    char msg[160];
    int n = snprintf(msg, sizeof(msg), "sandy-fw|%s|%ld|%s", version, size, sha_hex);
    if (n <= 0 || n >= (int)sizeof(msg)) return false;
    unsigned char hash[32], sig[80];
    size_t sig_len = unhex(sig_hex, sig, sizeof(sig));
    if (!sig_len) return false;
    if (mbedtls_md(mbedtls_md_info_from_type(MBEDTLS_MD_SHA256),
                   (const unsigned char *)msg, (size_t)n, hash) != 0) return false;

    mbedtls_pk_context pk;
    mbedtls_pk_init(&pk);
    int r = mbedtls_pk_parse_public_key(&pk, (const unsigned char *)fw_pubkey_pem_start,
                                        fw_pubkey_pem_end - fw_pubkey_pem_start);
    if (r == 0) r = mbedtls_pk_verify(&pk, MBEDTLS_MD_SHA256, hash, sizeof(hash), sig, sig_len);
    mbedtls_pk_free(&pk);
    return r == 0;
}

static esp_http_client_handle_t http_open(const char *url) {
    esp_http_client_config_t cfg = {
        .url               = url,
        .crt_bundle_attach = esp_crt_bundle_attach,   // the server's real certificate
        .timeout_ms        = 15000,
        .buffer_size       = 2048,
        .event_handler     = clock_http_event,   // its Date sets a clock SNTP could not
    };
    esp_http_client_handle_t c = esp_http_client_init(&cfg);
    if (c && esp_http_client_open(c, 0) != ESP_OK) {
        esp_http_client_cleanup(c);
        return NULL;
    }
    return c;
}

// Any HTTP answer proves TLS, clock and route work.
static bool ota_server_answers(void) {
    if (!net_claim(NET_OWNER_OTA)) return false;   // a call is on; ask later
    char base[96], url[256];
    bool ok = false;
    if (reach_api_base(base, sizeof(base))) {
        snprintf(url, sizeof(url), "%s/api/firmware/manifest?device_id=%s&v=%s",
                 base, identity()->device_id, SANDY_FW_VERSION);
        esp_http_client_handle_t c = http_open(url);
        if (c) {
            esp_http_client_fetch_headers(c);
            int st = esp_http_client_get_status_code(c);
            ok = st == 200 || st == 204;
            esp_http_client_cleanup(c);
            if (ok) reach_mark();
        }
    }
    net_release(NET_OWNER_OTA);
    return ok;
}

static ota_result_t ota_check_once(void) {
    char base[96], url[256];
    if (!reach_api_base(base, sizeof(base))) return OTA_DONE;
    snprintf(url, sizeof(url), "%s/api/firmware/manifest?device_id=%s&v=%s",
             base, identity()->device_id, SANDY_FW_VERSION);

    esp_http_client_handle_t c = http_open(url);
    if (!c) { ESP_LOGW(TAG, "update check: server not reachable"); return OTA_RETRY; }
    esp_http_client_fetch_headers(c);
    int status = esp_http_client_get_status_code(c);
    if (status == 204) {
        esp_http_client_cleanup(c);
        ESP_LOGI(TAG, "update check: %s is current", SANDY_FW_VERSION);
        return OTA_DONE;
    }
    char *js = calloc(1, OTA_MANIFEST_MAX + 1);
    int got = js ? esp_http_client_read_response(c, js, OTA_MANIFEST_MAX) : -1;
    esp_http_client_cleanup(c);
    if (status != 200 || got <= 0) {
        ESP_LOGW(TAG, "update check: HTTP %d", status);
        free(js);
        return OTA_RETRY;
    }

    char version[24], sha[65], sig[161], path[96];
    long size = json_num(js, "size");
    bool ok = json_str(js, "version", version, sizeof(version)) &&
              json_str(js, "sha256", sha, sizeof(sha)) &&
              json_str(js, "signature", sig, sizeof(sig)) &&
              json_str(js, "url", path, sizeof(path)) && size > 0;
    free(js);
    if (!ok) { ESP_LOGW(TAG, "update check: unreadable manifest"); return OTA_RETRY; }
    if (version_cmp(version, SANDY_FW_VERSION) <= 0) {
        ESP_LOGI(TAG, "update check: %s offered, not newer than %s", version, SANDY_FW_VERSION);
        return OTA_DONE;
    }
    if (ota_version_is_bad(version)) {
        ESP_LOGW(TAG, "update %s failed its trials — not trying again", version);
        return OTA_DONE;
    }
    if (!ota_release_signed(version, size, sha, sig)) {
        ESP_LOGE(TAG, "update %s: BAD SIGNATURE — refused", version);
        return OTA_DONE;
    }

    const esp_partition_t *slot = esp_ota_get_next_update_partition(NULL);
    if (!slot || size > (long)slot->size) {
        ESP_LOGE(TAG, "update %s: does not fit (%ld bytes)", version, size);
        return OTA_DONE;
    }
    const int rssi = wifi_sandy_rssi();
    if (atomic_exchange(&s_ota_force, false)) {
        // He chose a download that may crawl over waiting: the hash check below still
        // discards anything cut short, and a failure retries without the force.
        if (rssi != 0 && rssi < OTA_MIN_RSSI)
            ESP_LOGW(TAG, "update %s: signal %d dBm is weak, downloading anyway (asked)",
                     version, rssi);
    } else if (rssi != 0 && rssi < OTA_MIN_RSSI) {
        ESP_LOGW(TAG, "update %s: signal %d dBm too weak to download — later", version, rssi);
        return OTA_RETRY;
    }
    ESP_LOGW(TAG, "update %s: signed release, downloading %ld bytes", version, size);
    // On her face from here to the restart: pulling the plug now costs the update.
    status_set(SANDY_PART_UPDATE, SANDY_ST_UPDATING);

    snprintf(url, sizeof(url), "%s%s", base, path);
    c = http_open(url);
    if (!c) {
        ESP_LOGW(TAG, "update %s: download failed to start", version);
        status_set(SANDY_PART_UPDATE, SANDY_ST_OK);
        return OTA_RETRY;
    }
    esp_http_client_fetch_headers(c);
    if (esp_http_client_get_status_code(c) != 200) {
        ESP_LOGW(TAG, "update %s: HTTP %d", version, esp_http_client_get_status_code(c));
        esp_http_client_cleanup(c);
        status_set(SANDY_PART_UPDATE, SANDY_ST_OK);
        return OTA_RETRY;
    }

    esp_ota_handle_t h;
    voice_hold_for_update(true);   // until the restart, or until this attempt is given up
    if (esp_ota_begin(slot, size, &h) != ESP_OK) {
        voice_hold_for_update(false);
        esp_http_client_cleanup(c);
        status_set(SANDY_PART_UPDATE, SANDY_ST_OK);
        return OTA_RETRY;
    }
    unsigned char *buf = malloc(OTA_BUF);
    mbedtls_md_context_t sh;
    mbedtls_md_init(&sh);
    bool fail = buf == NULL ||
                mbedtls_md_setup(&sh, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 0) != 0 ||
                mbedtls_md_starts(&sh) != 0;
    long total = 0;
    while (!fail && total < size) {
        int n = esp_http_client_read(c, (char *)buf, OTA_BUF);
        if (n <= 0) { fail = true; break; }
        if (total + n > size) { fail = true; break; }   // more than was signed
        if (mbedtls_md_update(&sh, buf, (size_t)n) != 0) { fail = true; break; }
        if (esp_ota_write(h, buf, n) != ESP_OK) fail = true;
        total += n;
    }
    esp_http_client_cleanup(c);
    free(buf);

    unsigned char digest[32] = {0};
    char digest_hex[65];
    if (!fail && mbedtls_md_finish(&sh, digest) != 0) fail = true;
    mbedtls_md_free(&sh);
    for (int i = 0; i < 32; i++) snprintf(digest_hex + 2 * i, 3, "%02x", digest[i]);

    if (fail || total != size || strcasecmp(digest_hex, sha) != 0) {
        ESP_LOGE(TAG, "update %s: download did not match what was signed — discarded", version);
        esp_ota_abort(h);
        voice_hold_for_update(false);
        status_set(SANDY_PART_UPDATE, SANDY_ST_OK);
        return OTA_RETRY;
    }
    // Noted before the switch: a trial that fails must find its version written down,
    // or the old image takes the same release again a minute later.
    bool installed = esp_ota_end(h) == ESP_OK && ota_nvs_note_trying(version);
    if (installed && esp_ota_set_boot_partition(slot) != ESP_OK) {
        ota_nvs_drop_trying(version);
        installed = false;
    }
    if (!installed) {
        ESP_LOGE(TAG, "update %s: image not installed — trying again", version);
        voice_hold_for_update(false);
        status_set(SANDY_PART_UPDATE, SANDY_ST_OK);
        return OTA_RETRY;
    }
    ESP_LOGW(TAG, "update %s installed — restarting", version);
    events_note_restart("update_installed");
    nvs_flush_deferred();
    vTaskDelay(pdMS_TO_TICKS(1000));
    esp_restart();
    return OTA_DONE;
}

static void ota_check_task(void *arg) {
    (void)arg;
    // Claim the network (taken at the wake word, before the WSS handshake) so OTA
    // never overlaps a voice session. Claim first, check the rest after.
    if (!s_confirmed) {
        // An image on trial installs nothing else.
        ESP_LOGI(TAG, "update check skipped (this image is still on trial)");
        ota_retry_in(OTA_RETRY_MS);
    } else if (wifi_sandy_is_connected() && net_claim(NET_OWNER_OTA)) {
        if (!voice_is_connected()) {
            // esp_restart()s on a successful install.
            if (ota_check_once() == OTA_RETRY) {
                s_fail_retry_ms = s_fail_retry_ms ? s_fail_retry_ms * 2 : OTA_RETRY_MS;
                if (s_fail_retry_ms > OTA_FAIL_RETRY_MAX_MS) s_fail_retry_ms = OTA_FAIL_RETRY_MAX_MS;
                ESP_LOGW(TAG, "update failed — next try in %d min", (int)(s_fail_retry_ms / 60000));
                ota_retry_in(s_fail_retry_ms);
            } else {
                s_fail_retry_ms = 0;
            }
        } else {
            ESP_LOGI(TAG, "update check skipped (in a call), retrying in %d min",
                     (int)(OTA_RETRY_MS / 60000));
            ota_retry_in(OTA_RETRY_MS);
        }
        net_release(NET_OWNER_OTA);
    } else {
        ESP_LOGI(TAG, "update check skipped (offline or in a call), retrying in %d min",
                 (int)(OTA_RETRY_MS / 60000));
        ota_retry_in(OTA_RETRY_MS);
    }
    // A check that never reached the signal test (offline, a call, on trial) leaves no force
    // for the six-hourly one to inherit.
    atomic_store(&s_ota_force, false);
    atomic_store(&s_ota_running, false);
    vTaskDelete(NULL);
}

static void spawn_check(void) {
    if (atomic_exchange(&s_ota_running, true)) return;
    // Internal RAM stack: PSRAM is unreachable while esp_ota_write disables the cache.
    if (xTaskCreate(ota_check_task, "ota_check", 6144, NULL, 2, NULL) != pdPASS) {
        atomic_store(&s_ota_running, false);
        ESP_LOGW(TAG, "update check: no memory for the task");
    }
}

static void ota_timer_cb(void *arg) {
    (void)arg;
    spawn_check();
    esp_timer_start_once(s_ota_timer, OTA_PERIOD_MS * 1000);
}

void ota_updates_start(void) {
    const esp_timer_create_args_t a = { .callback = ota_timer_cb, .name = "ota" };
    if (esp_timer_create(&a, &s_ota_timer) == ESP_OK) {
        esp_timer_start_once(s_ota_timer, (int64_t)OTA_FIRST_CHECK_MS * 1000);
    }
}

void ota_check_now(bool force) {
    // Set before the spawn so the check it starts sees it. A press while a check is already
    // running is dropped with it, as an unforced one is.
    if (atomic_load(&s_ota_running)) return;
    atomic_store(&s_ota_force, force);
    spawn_check();
}

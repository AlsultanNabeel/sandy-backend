#include "sandy_events.h"
#include "sandy_wifi.h"
#include "config.h"
#include "sandy_provision.h"
#include "sandy_status.h"
#include "esp_wifi.h"
#include "nvs.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "esp_log.h"
#include "esp_system.h"   // esp_restart — factory reset
#include "nvs_flash.h"    // nvs_flash_erase — factory reset
#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/event_groups.h"
#include "freertos/semphr.h"
#include "sandy_identity.h"
#include "sandy_reach.h"
#include "esp_timer.h"

// WPA2 floor with a password; an empty password means an open network.
static wifi_auth_mode_t auth_threshold(const char *pass) {
    return (pass && pass[0]) ? WIFI_AUTH_WPA2_PSK : WIFI_AUTH_OPEN;
}
static const char *TAG = "wifi";
static char s_ip[16] = "";   // آخر عنوان أخذناه، للنبضة

#define WIFI_CONNECTED_BIT  BIT0

// Paced, uncapped retry: the old ten-try cap left the robot offline after router reboots.
#define WIFI_RETRY_MS       5000
// Back off to this on repeated failures.
#define WIFI_RETRY_MAX_MS   60000
// Consecutive "wrong password" answers before saying so; one could be a busy-router timeout.
#define WIFI_BAD_PASS_AFTER 3

static EventGroupHandle_t s_eg;
static TaskHandle_t       s_retry_task;

// Declared here: the retry task reads it.
static volatile bool s_switching;
static volatile bool s_hold;      // wifi_sandy_hold: a scan owns the radio
static volatile int  s_bad_pass_count;
static volatile bool s_had_ip_this_try;

// The saved networks (WIFI_NETS_MAX), last joined first; defined with the store below.
static volatile int s_net_count;
static void nets_next(void);
static void nets_promote_current(void);

// A handshake that timed out is a wrong password only when the router is heard well;
// from a weak signal it is just the radio losing frames.
#define WIFI_BAD_PASS_MIN_RSSI  (-70)

// Reasons meaning "the router refused us" rather than "no router" or "too far".
static bool reason_is_bad_password(int r, int rssi) {
    if (r == WIFI_REASON_AUTH_FAIL || r == WIFI_REASON_MIC_FAILURE) return true;
    const bool timed_out = r == WIFI_REASON_4WAY_HANDSHAKE_TIMEOUT ||
                           r == WIFI_REASON_HANDSHAKE_TIMEOUT || r == WIFI_REASON_AUTH_EXPIRE;
    return timed_out && rssi < 0 && rssi >= WIFI_BAD_PASS_MIN_RSSI;   // 0 = not reported
}

void wifi_sandy_hold(bool hold) { s_hold = hold; }

bool wifi_sandy_password_rejected(void) { return s_bad_pass_count >= WIFI_BAD_PASS_AFTER; }

static void _handler(void *arg, esp_event_base_t base, int32_t id, void *data) {
    if (base == WIFI_EVENT) {
        if (id == WIFI_EVENT_STA_START) {
            esp_wifi_connect();
        } else if (id == WIFI_EVENT_STA_DISCONNECTED) {
            wifi_event_sta_disconnected_t *ev = (wifi_event_sta_disconnected_t *)data;
            const bool was_up = (xEventGroupGetBits(s_eg) & WIFI_CONNECTED_BIT) != 0;
            xEventGroupClearBits(s_eg, WIFI_CONNECTED_BIT);
            s_ip[0] = '\0';   // no address now; never report the old one
            // Only on the up→down edge: retry at once so a voice call survives the gap.
            if (was_up && s_retry_task) xTaskNotifyGive(s_retry_task);
            const int reason = ev ? ev->reason : -1;
            const int rssi = ev ? ev->rssi : -127;
            const bool refused = reason_is_bad_password(reason, rssi);
            if (refused) {
                if (s_bad_pass_count < 1000) s_bad_pass_count++;
            } else if (reason == WIFI_REASON_NO_AP_FOUND && s_net_count <= 1) {
                // No router at all is a different answer. With several saved networks the
                // absent ones are tried between the refusals and neither count nor clear.
                s_bad_pass_count = 0;
            }
            ESP_LOGW(TAG, "disconnected (reason=%d rssi=%d%s)", reason, rssi,
                     refused ? ", password refused" : "");
            if (was_up) {   // the drop, not every failed retry after it
                char d[48];
                snprintf(d, sizeof(d), "reason %d, rssi %d", reason, rssi);
                events_add("wifi", "lost", d);
            }
        }
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        ip_event_got_ip_t *ev = (ip_event_got_ip_t *)data;
        ESP_LOGI(TAG, "IP: " IPSTR, IP2STR(&ev->ip_info.ip));
        // نحفظه للنبضة: العنوان بيتغيّر مع الراوتر.
        snprintf(s_ip, sizeof(s_ip), IPSTR, IP2STR(&ev->ip_info.ip));
        s_bad_pass_count = 0;
        events_add("wifi", "connected", NULL);
        xEventGroupSetBits(s_eg, WIFI_CONNECTED_BIT);
        status_set(SANDY_PART_NET, SANDY_ST_OK);   // Wi-Fi owns its own recovery
    }
}

// Retries forever while down; pacing lives here, off the event task.
static void _retry_task(void *arg) {
    uint32_t tries = 0;
    uint32_t wait_ms = WIFI_RETRY_MS;
    for (;;) {
        if (xEventGroupGetBits(s_eg) & WIFI_CONNECTED_BIT) {
            tries = 0;
            wait_ms = WIFI_RETRY_MS;
            nets_promote_current();   // the one that works goes first, for the next boot
        } else if (s_switching || s_hold) {
            // A credential test owns the radio: reconnecting now would fail it as "wrong password".
            tries = 0;
#if ENABLE_PROVISION
        } else if (provision_is_active()) {
            // In setup mode, still try the saved network every half minute.
            wait_ms = WIFI_RETRY_MS;
            if (++tries % 6 == 0 && wifi_sandy_ssid()[0]) {
                nets_next();   // each saved network in turn
                esp_wifi_connect();
            }
#endif
        } else {
            tries++;
            // Log the first try, then once a minute (the remote log buffer is 8 KB).
            if (tries == 1 || tries % 12 == 0) {
                ESP_LOGI(TAG, "reconnecting (attempt %lu, next in %lus)",
                         (unsigned long)tries, (unsigned long)(wait_ms / 1000));
            }
            // The first try after a drop is the same network (a blip); then each saved one
            // in turn, so a board carried to another known place joins it by itself.
            if (tries > 1) nets_next();
            esp_wifi_connect();
            // 5 s while it might be a blip, then back off; never so far that one network
            // waits more than WIFI_RETRY_MAX_MS for its turn.
            const int n = s_net_count > 1 ? s_net_count : 1;
            uint32_t cap = WIFI_RETRY_MAX_MS / n;
            if (cap < WIFI_RETRY_MS) cap = WIFI_RETRY_MS;
            if (tries > 6 && wait_ms < cap) {
                wait_ms = wait_ms * 2 > cap ? cap : wait_ms * 2;
            }
        }
        // Woken early by a fresh drop.
        if (ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(wait_ms))) {
            tries = 0;
            wait_ms = WIFI_RETRY_MS;
        }
    }
}

// Report and bail instead of aborting: keep the face and wake word alive.
#define WIFI_TRY(what, call)                                                   \
    do {                                                                       \
        esp_err_t _e = (call);                                                 \
        if (_e != ESP_OK) {                                                    \
            ESP_LOGE(TAG, "%s: %s", (what), esp_err_to_name(_e));              \
            return _e;                                                         \
        }                                                                      \
    } while (0)

// ── بيانات الشبكة ──

#define WIFI_NS   "sandy_wifi"
// Slot 0 keeps the old single network's keys, so a stored network is already the first of
// the list (nothing to migrate) and an older image rolled back to still joins the last one
// that worked. Slots 1.. are "ssid1"/"pass1" and on.
#define K_SSID    "ssid"
#define K_PASS    "pass"
#define K_TRYING  "trying"

typedef struct { char ssid[33]; char pass[65]; } wifi_net_t;
static wifi_net_t s_nets[WIFI_NETS_MAX];   // last joined first
static volatile int s_net_cur;             // the one being tried or joined
static SemaphoreHandle_t s_nets_mx;

static char s_ssid[33];   // s_nets[s_net_cur], or the built-in one with nothing saved
static char s_pass[65];

const char *wifi_sandy_ssid(void) { return s_ssid; }

// مسح المصنع — للبيع أو الإهداء: ما لازم تنباع بيانات بيت البائع مع الجهاز.
void wifi_sandy_factory_reset(void) {
    // بنمسح الذاكرة كلها (مش sandy_wifi بس) وبنرجّع الهويّة بس، لأنها للجهاز مش للمالك.
    esp_wifi_restore();   // the driver's own copy (nvs.net80211)
    esp_err_t e = nvs_flash_erase();
    if (e == ESP_OK) e = nvs_flash_init();
    if (e == ESP_OK) e = identity_save();
    ESP_LOGW(TAG, "factory reset — %s", e == ESP_OK ? "everything erased, identity kept"
                                                    : esp_err_to_name(e));
    // تأخير بسيط عشان يوصل الردّ للتطبيق قبل إعادة التشغيل.
    vTaskDelay(pdMS_TO_TICKS(500));
    events_note_restart("factory_reset");
    esp_restart();
}

static void _nvs_get_str(nvs_handle_t h, const char *key, char *out, size_t cap) {
    size_t len = cap;
    if (nvs_get_str(h, key, out, &len) != ESP_OK) out[0] = '\0';
}

static void slot_keys(int i, char *ks, char *kp) {
    if (i == 0) {
        strcpy(ks, K_SSID);
        strcpy(kp, K_PASS);
    } else {
        sprintf(ks, K_SSID "%d", i);
        sprintf(kp, K_PASS "%d", i);
    }
}

// Writes the whole list (an unchanged entry costs no flash: NVS skips an equal value) and
// erases the slots past its end. Called with s_nets_mx held.
static esp_err_t nets_save(nvs_handle_t h) {
    esp_err_t e = ESP_OK;
    for (int i = 0; i < WIFI_NETS_MAX && e == ESP_OK; i++) {
        char ks[8], kp[8];
        slot_keys(i, ks, kp);
        if (i < s_net_count) {
            e = nvs_set_str(h, ks, s_nets[i].ssid);
            if (e == ESP_OK) e = nvs_set_str(h, kp, s_nets[i].pass);
        } else {
            nvs_erase_key(h, ks);   // ESP_ERR_NVS_NOT_FOUND for a slot never used
            nvs_erase_key(h, kp);
        }
    }
    return e;
}

static void nets_lock(void)   { if (s_nets_mx) xSemaphoreTake(s_nets_mx, portMAX_DELAY); }
static void nets_unlock(void) { if (s_nets_mx) xSemaphoreGive(s_nets_mx); }

// Moves entry i to the front; a new one comes in at i == s_net_count, and the oldest falls
// off a full list. Called with s_nets_mx held.
static void nets_to_front(int i, const char *ssid, const char *pass) {
    wifi_net_t n = { 0 };
    snprintf(n.ssid, sizeof(n.ssid), "%s", ssid);
    snprintf(n.pass, sizeof(n.pass), "%s", pass ? pass : "");
    if (i >= s_net_count) {
        if (s_net_count < WIFI_NETS_MAX) i = s_net_count++;
        else i = WIFI_NETS_MAX - 1;
    }
    memmove(&s_nets[1], &s_nets[0], (size_t)i * sizeof(wifi_net_t));
    s_nets[0] = n;
    s_net_cur = 0;
}

static void apply_config(const char *ssid, const char *pass);

// The next saved network takes the radio (from the retry task, with the radio free).
static void nets_next(void) {
    if (s_net_count < 2) return;
    nets_lock();
    s_net_cur = (s_net_cur + 1) % s_net_count;
    snprintf(s_ssid, sizeof(s_ssid), "%s", s_nets[s_net_cur].ssid);
    snprintf(s_pass, sizeof(s_pass), "%s", s_nets[s_net_cur].pass);
    nets_unlock();
    ESP_LOGI(TAG, "trying saved network '%s' (%d of %d)", s_ssid, s_net_cur + 1, s_net_count);
    esp_wifi_disconnect();
    apply_config(s_ssid, s_pass);
}

// Joined through a saved network that is not first: it goes first, so the next boot and
// the next drop try it before the others.
static void nets_promote_current(void) {
    // Not during a switch: the link up then is the network on trial, not s_net_cur.
    if (s_switching || s_net_cur == 0 || s_net_cur >= s_net_count) return;
    nets_lock();
    const wifi_net_t n = s_nets[s_net_cur];
    nets_to_front(s_net_cur, n.ssid, n.pass);
    nvs_handle_t h;
    esp_err_t e = nvs_open(WIFI_NS, NVS_READWRITE, &h);
    if (e == ESP_OK) {
        e = nets_save(h);
        if (e == ESP_OK) e = nvs_commit(h);
        nvs_close(h);
    }
    nets_unlock();
    if (e == ESP_OK) ESP_LOGI(TAG, "'%s' joined, first of the saved networks now", n.ssid);
    else ESP_LOGW(TAG, "could not save the networks' order: %s", esp_err_to_name(e));
}

static void _load_creds(void) {
    snprintf(s_ssid, sizeof(s_ssid), "%s", identity()->wifi_ssid);
    snprintf(s_pass, sizeof(s_pass), "%s", identity()->wifi_pass);
    s_net_count = 0;
    s_net_cur = 0;

    nvs_handle_t h;
    if (nvs_open(WIFI_NS, NVS_READWRITE, &h) != ESP_OK) return;

    // حارس الإقلاع: علامة «قيد التجربة» بتنمسح عند كل إقلاع، والشبكة المحفوظة
    // بتنقرا دايمًا لأنها آخر شبكة نجحت.
    uint8_t trying = 0;
    if (nvs_get_u8(h, K_TRYING, &trying) == ESP_OK && trying) {
        ESP_LOGW(TAG, "a network switch was interrupted — back on the last good one");
        nvs_erase_key(h, K_TRYING);
        if (nvs_commit(h) != ESP_OK) ESP_LOGW(TAG, "could not clear the switch marker");
    }
    // Slot 0 is the old single network's keys: a board that kept one network reads it as a
    // list of one. A gap is skipped, not taken as the end.
    for (int i = 0; i < WIFI_NETS_MAX; i++) {
        char ks[8], kp[8];
        slot_keys(i, ks, kp);
        wifi_net_t *n = &s_nets[s_net_count];
        _nvs_get_str(h, ks, n->ssid, sizeof(n->ssid));
        _nvs_get_str(h, kp, n->pass, sizeof(n->pass));
        if (n->ssid[0]) s_net_count++;
    }
    if (s_net_count) {
        snprintf(s_ssid, sizeof(s_ssid), "%s", s_nets[0].ssid);
        snprintf(s_pass, sizeof(s_pass), "%s", s_nets[0].pass);
        ESP_LOGI(TAG, "using saved network '%s' (%d saved)", s_ssid, s_net_count);
    }
    nvs_close(h);
}

// حقول 802.11 بايتات بطول ثابت بلا صفر بالآخر؛ snprintf كانت تقصّ آخر حرف
// من اسم طوله ٣٢.
static void set_wifi_field(uint8_t *dst, size_t cap, const char *src) {
    size_t n = src ? strlen(src) : 0;
    if (n > cap) n = cap;
    memset(dst, 0, cap);
    if (n) memcpy(dst, src, n);
}

static void apply_config(const char *ssid, const char *pass) {
    wifi_config_t cfg = { 0 };
    set_wifi_field(cfg.sta.ssid, sizeof(cfg.sta.ssid), ssid);
    set_wifi_field(cfg.sta.password, sizeof(cfg.sta.password), pass ? pass : "");
    cfg.sta.threshold.authmode = auth_threshold(pass);
    cfg.sta.pmf_cfg.capable = true;
    cfg.sta.pmf_cfg.required = false;
    esp_wifi_set_config(WIFI_IF_STA, &cfg);
}

// How long a word from the server may still be one the old network brought.
#define WIFI_OLD_WORDS_MS 2000

wifi_switch_result_t wifi_sandy_switch(const char *ssid, const char *pass) {
    if (!ssid || !*ssid || strlen(ssid) > 32 || (pass && strlen(pass) > 64)) {
        return WIFI_SWITCH_BAD_ARGS;
    }
    if (s_switching) return WIFI_SWITCH_BUSY;
    s_switching = true;

    char old_ssid[33], old_pass[65];
    snprintf(old_ssid, sizeof(old_ssid), "%s", s_ssid);
    snprintf(old_pass, sizeof(old_pass), "%s", s_pass);

    // «قيد التجربة» بينكتب قبل ما نلمس الراديو.
    nvs_handle_t h;
    if (nvs_open(WIFI_NS, NVS_READWRITE, &h) != ESP_OK ||
        nvs_set_u8(h, K_TRYING, 1) != ESP_OK || nvs_commit(h) != ESP_OK) {
        // Without the marker, a power cut could boot into an unproven network.
        ESP_LOGE(TAG, "could not mark the trial — switch refused");
        s_switching = false;
        return WIFI_SWITCH_FAILED;
    }
    nvs_close(h);

    ESP_LOGW(TAG, "trying network '%s' (%d s for an address and %d for the server, "
             "then back to '%s')", ssid, WIFI_TRY_WINDOW_MS / 1000,
             WIFI_REACH_WINDOW_MS / 1000, old_ssid);

    wifi_config_t cfg = { 0 };
    set_wifi_field(cfg.sta.ssid, sizeof(cfg.sta.ssid), ssid);
    set_wifi_field(cfg.sta.password, sizeof(cfg.sta.password), pass ? pass : "");
    cfg.sta.threshold.authmode = auth_threshold(pass);
    cfg.sta.pmf_cfg.capable = true;

    // Clear the old link's bits first, or the wait below sees them and saves an untried password.
    xEventGroupClearBits(s_eg, WIFI_CONNECTED_BIT);
    s_ip[0] = '\0';
    s_bad_pass_count = 0;
    esp_wifi_disconnect();
    esp_wifi_set_config(WIFI_IF_STA, &cfg);
    esp_wifi_connect();

    // بننتظر عنوان مش «اتصال»: بلا عنوان ما في وصول للخادم.
    const int step_ms = 250;
    int waited = 0;
    bool ok = false;
    while (waited < WIFI_TRY_WINDOW_MS) {
        vTaskDelay(pdMS_TO_TICKS(step_ms));
        waited += step_ms;
        if (wifi_sandy_is_connected() && wifi_sandy_ip()[0]) { ok = true; break; }
        if (wifi_sandy_password_rejected()) break;   // no point waiting it out
    }
    const bool bad_pass = !ok && wifi_sandy_password_rejected();

    // An address is not a way out: the server has to answer through it, or the board is
    // kept on a network that reaches nothing (a phone hotspot with no data, a sign-in page)
    // with the setup network never coming up, since the Wi-Fi itself is fine. Asked on a fresh
    // connection only: the control link from the old network can look alive for a while.
    // A board with no server address cannot ask.
    bool no_server = false;
    if (ok) {
        const int64_t got_ip = esp_timer_get_time() / 1000;
        ok = false;
        for (;;) {
            const int64_t now = esp_timer_get_time() / 1000;
            if (now - got_ip >= WIFI_REACH_WINDOW_MS || !wifi_sandy_is_connected()) break;
            const reach_t r = reach_probe();
            if (r == REACH_OK || r == REACH_UNSET) { ok = true; break; }
            // A call or an update holds the network, so nothing can be asked: a word from the
            // server on it is the same answer, once what the old network left queued is read.
            if (r == REACH_BUSY && reach_last_ms() > got_ip + WIFI_OLD_WORDS_MS) { ok = true; break; }
            vTaskDelay(pdMS_TO_TICKS(r == REACH_BUSY ? 500 : 2000));
        }
        no_server = !ok;
    }

    if (nvs_open(WIFI_NS, NVS_READWRITE, &h) == ESP_OK) {
        esp_err_t e = ESP_OK;
        if (ok) {
            // Kept first of the saved networks (the same name again replaces its old
            // password); the others stay, up to WIFI_NETS_MAX, the oldest dropped.
            nets_lock();
            int at = 0;
            while (at < s_net_count && strcmp(s_nets[at].ssid, ssid)) at++;
            nets_to_front(at, ssid, pass);
            e = nets_save(h);
            nets_unlock();
        }
        nvs_erase_key(h, K_TRYING);
        if (e == ESP_OK) e = nvs_commit(h);
        nvs_close(h);
        if (e != ESP_OK) ESP_LOGE(TAG, "the new network works but was not saved: %s",
                                  esp_err_to_name(e));
    }

    if (ok) {
        snprintf(s_ssid, sizeof(s_ssid), "%s", ssid);
        snprintf(s_pass, sizeof(s_pass), "%s", pass ? pass : "");
        ESP_LOGI(TAG, "switched to '%s' — saved, %d networks kept", s_ssid, s_net_count);
        s_switching = false;
        return WIFI_SWITCH_OK;
    }

    ESP_LOGW(TAG, "'%s' %s — going back to '%s'", ssid,
             bad_pass ? "refused the password"
                      : no_server ? "has no way to the server" : "did not come up", old_ssid);
    xEventGroupClearBits(s_eg, WIFI_CONNECTED_BIT);
    s_ip[0] = '\0';
    s_bad_pass_count = 0;
    wifi_config_t back = { 0 };
    set_wifi_field(back.sta.ssid, sizeof(back.sta.ssid), old_ssid);
    set_wifi_field(back.sta.password, sizeof(back.sta.password), old_pass);
    back.sta.threshold.authmode = auth_threshold(old_pass);
    back.sta.pmf_cfg.capable = true;
    esp_wifi_disconnect();
    esp_wifi_set_config(WIFI_IF_STA, &back);
    esp_wifi_connect();
    s_switching = false;
    if (bad_pass) return WIFI_SWITCH_BAD_PASSWORD;
    return no_server ? WIFI_SWITCH_NO_SERVER : WIFI_SWITCH_FAILED;
}

esp_err_t wifi_sandy_start(void) {
    s_eg = xEventGroupCreate();
    if (!s_eg) return ESP_ERR_NO_MEM;
    s_nets_mx = xSemaphoreCreateMutex();
    if (!s_nets_mx) return ESP_ERR_NO_MEM;

    WIFI_TRY("netif init", esp_netif_init());
    WIFI_TRY("event loop", esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t init_cfg = WIFI_INIT_CONFIG_DEFAULT();
    WIFI_TRY("wifi init", esp_wifi_init(&init_cfg));
    // RAM storage: our `sandy_wifi` copy is the only one; a driver copy would survive a reset.
    WIFI_TRY("wifi storage", esp_wifi_set_storage(WIFI_STORAGE_RAM));

    WIFI_TRY("wifi events", esp_event_handler_instance_register(
        WIFI_EVENT, ESP_EVENT_ANY_ID, _handler, NULL, NULL));
    WIFI_TRY("ip events", esp_event_handler_instance_register(
        IP_EVENT, IP_EVENT_STA_GOT_IP, _handler, NULL, NULL));

    // المحفوظة تغلب المكتوبة بالكود؛ المكتوبة بتضل خطّ رجعة.
    _load_creds();
    wifi_config_t wifi_cfg = { 0 };
    set_wifi_field(wifi_cfg.sta.ssid, sizeof(wifi_cfg.sta.ssid), s_ssid);
    set_wifi_field(wifi_cfg.sta.password, sizeof(wifi_cfg.sta.password), s_pass);
    wifi_cfg.sta.threshold.authmode = auth_threshold(s_pass);
    wifi_cfg.sta.pmf_cfg.capable = true;
    wifi_cfg.sta.pmf_cfg.required = false;
    WIFI_TRY("set mode", esp_wifi_set_mode(WIFI_MODE_STA));
    WIFI_TRY("set config", esp_wifi_set_config(WIFI_IF_STA, &wifi_cfg));
    WIFI_TRY("wifi start", esp_wifi_start());
    // No modem sleep: DTIM naps turn the audio stream into bursts and choppy playback.
    WIFI_TRY("power save off", esp_wifi_set_ps(WIFI_PS_NONE));
    // Full transmit power (20 dBm, in quarter dBm), said once so the log shows what the radio has.
    WIFI_TRY("tx power", esp_wifi_set_max_tx_power(80));
    {
        int8_t q = 0;
        wifi_ps_type_t ps = WIFI_PS_MIN_MODEM;
        esp_wifi_get_max_tx_power(&q);
        esp_wifi_get_ps(&ps);
        ESP_LOGI(TAG, "radio: tx power %d.%02d dBm, power save %s", q / 4, (q % 4) * 25,
                 ps == WIFI_PS_NONE ? "off" : "ON");
    }

    xTaskCreate(_retry_task, "wifi_retry", 3072, NULL, 3, &s_retry_task);

    // Non-blocking: association happens in the background; voice and the link wait for it.
    ESP_LOGI(TAG, "radio up — associating with '%s' in the background", s_ssid);
    return ESP_OK;
}
#undef WIFI_TRY

const char *wifi_sandy_ip(void) {
    return s_ip;
}

int wifi_sandy_rssi(void) {
    if (!wifi_sandy_is_connected()) return 0;
    wifi_ap_record_t ap;
    if (esp_wifi_sta_get_ap_info(&ap) != ESP_OK) return 0;
    return ap.rssi;
}

bool wifi_sandy_is_connected(void) {
    if (!s_eg) return false;
    return (xEventGroupGetBits(s_eg) & WIFI_CONNECTED_BIT) != 0;
}

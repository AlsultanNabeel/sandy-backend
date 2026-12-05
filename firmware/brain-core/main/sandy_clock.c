#include "sandy_clock.h"
#include "config.h"
#if ENABLE_WIFI
#include "sandy_wifi.h"
#endif

#include <stdio.h>
#include <string.h>
#include <strings.h>
#include <sys/time.h>
#include <time.h>

#include "esp_log.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_timer.h"

static const char *TAG = "clock";

static volatile bool s_refused;
static int64_t s_started_ms;

static int64_t now_ms(void) {
    return esp_timer_get_time() / 1000;
}

static void on_sync(struct timeval *tv) {
    (void)tv;
    s_refused = false;
    ESP_LOGI(TAG, "clock synced");
}

static void start(void) {
    static char gw[16];
    esp_netif_ip_info_t ip;
    esp_netif_t *sta = esp_netif_get_handle_from_ifkey("WIFI_STA_DEF");
    if (sta && esp_netif_get_ip_info(sta, &ip) == ESP_OK && ip.gw.addr) {
        esp_ip4addr_ntoa(&ip.gw, gw, sizeof(gw));
    } else {
        snprintf(gw, sizeof(gw), "pool.ntp.org");   // no gateway yet: one public server twice
    }
    esp_sntp_config_t cfg = ESP_NETIF_SNTP_DEFAULT_CONFIG_MULTIPLE(4,
        ESP_SNTP_SERVER_LIST(gw, "time.google.com", "time.cloudflare.com", "pool.ntp.org"));
    cfg.sync_cb = on_sync;
    cfg.wait_for_sync = false;
    if (s_started_ms) esp_netif_sntp_deinit();   // a resync: start over, same servers
    if (esp_netif_sntp_init(&cfg) != ESP_OK) {
        ESP_LOGW(TAG, "sntp init failed");
        return;
    }
    s_started_ms = now_ms();
    ESP_LOGI(TAG, "clock: asking %s, then public servers", gw);
}

void clock_poll(void) {
#if ENABLE_WIFI
    if (!s_started_ms && wifi_sandy_is_connected()) start();
#endif
}

bool clock_ok(void) {
    return time(NULL) > 1700000000 && !s_refused;   // ~2023-11
}

// Days from 1970-01-01 to a civil date (proleptic Gregorian); newlib has no timegm.
static int64_t days_from_civil(int y, int m, int d) {
    y -= m <= 2;
    const int64_t era = (y >= 0 ? y : y - 399) / 400;
    const int64_t yoe = y - era * 400;
    const int64_t doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
    const int64_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return era * 146097 + doe - 719468;
}

// "Sun, 06 Nov 1994 08:49:37 GMT" (RFC 9110's only form servers send). Seconds since 1970.
static int64_t parse_http_date(const char *v) {
    static const char MONTHS[] = "JanFebMarAprMayJunJulAugSepOctNovDec";
    char mon[4] = {0};
    int d, y, hh, mm, ss;
    if (sscanf(v, "%*3s, %2d %3s %4d %2d:%2d:%2d GMT", &d, mon, &y, &hh, &mm, &ss) != 6) return -1;
    const char *at = strstr(MONTHS, mon);
    if (!at || strlen(mon) != 3 || (at - MONTHS) % 3) return -1;
    if (y < 2024 || y > 2099 || d < 1 || d > 31 || hh > 23 || mm > 59 || ss > 60) return -1;
    return days_from_civil(y, (int)(at - MONTHS) / 3 + 1, d) * 86400 + hh * 3600 + mm * 60 + ss;
}

// Only when SNTP has not done it (unset, or the server refused our time): SNTP stays the
// clock, this is its fallback on networks that shut UDP 123. Second resolution is plenty for
// the server's thirty-second window.
static void from_http_date(const char *v) {
    if (clock_ok()) return;
    const int64_t t = parse_http_date(v);
    if (t < 0) return;
    const struct timeval tv = { .tv_sec = (time_t)t, .tv_usec = 500000 };
    if (settimeofday(&tv, NULL) != 0) return;
    s_refused = false;
    ESP_LOGW(TAG, "clock set from the server's answer (no time server reached)");
}

esp_err_t clock_http_event(esp_http_client_event_t *e) {
    if (e->event_id == HTTP_EVENT_ON_HEADER && e->header_key && e->header_value &&
        !strcasecmp(e->header_key, "Date")) {
        from_http_date(e->header_value);
    }
    return ESP_OK;
}

void clock_refuse(void) { s_refused = true; }
bool clock_refused(void) { return s_refused; }
void clock_resync(void) { start(); }
int64_t clock_started_ms(void) { return s_started_ms; }

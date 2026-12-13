#include "sandy_ws_tls.h"

#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "esp_log.h"
#include "esp_crt_bundle.h"
#include "esp_transport.h"
#include "esp_transport_ssl.h"
#include "esp_transport_ws.h"
// The transport's own function table, to put the lock around the TLS transport's calls.
// Private to tcp_transport (main/CMakeLists.txt adds its folder), so it is pinned to the
// ESP-IDF we build with: a new IDF gets this file read again.
#include "esp_transport_internal.h"

static const char *TAG = "ws_tls";

// How long a read lets waiting writes go first before it takes its own turn anyway.
#define WRITE_FIRST_MAX_MS 50

static SemaphoreHandle_t s_turn;         // one call into the TLS session at a time
static SemaphoreHandle_t s_write_done;   // a waiting write has had its turn
static atomic_int s_writers;             // writes waiting for the turn or holding it

// The TLS transport's own calls (the same functions for every TLS transport).
static connect_func s_tls_connect;
static io_read_func s_tls_read;
static io_func s_tls_write;
static trans_func s_tls_close;

static int turn_connect(esp_transport_handle_t t, const char *host, int port, int timeout_ms) {
    xSemaphoreTake(s_turn, portMAX_DELAY);
    int r = s_tls_connect(t, host, port, timeout_ms);
    xSemaphoreGive(s_turn);
    return r;
}

static int turn_write(esp_transport_handle_t t, const char *buf, int len, int timeout_ms) {
    atomic_fetch_add(&s_writers, 1);
    const TickType_t wait = timeout_ms < 0 ? portMAX_DELAY : pdMS_TO_TICKS(timeout_ms);
    int r = ERR_TCP_TRANSPORT_CONNECTION_TIMEOUT;
    if (xSemaphoreTake(s_turn, wait) == pdTRUE) {
        r = s_tls_write(t, buf, len, timeout_ms);
        xSemaphoreGive(s_turn);
    } else {
        ESP_LOGW(TAG, "write waited %d ms for the TLS session", timeout_ms);
    }
    atomic_fetch_sub(&s_writers, 1);
    xSemaphoreGive(s_write_done);
    return r;
}

static int turn_read(esp_transport_handle_t t, char *buf, int len, int timeout_ms) {
    // Wait for data outside the lock, as the TLS read itself does first: a write never
    // waits behind a quiet socket. Only this task reads, so nothing is taken meanwhile.
    const int poll = esp_transport_poll_read(t, timeout_ms);
    if (poll < 0) return ERR_TCP_TRANSPORT_CONNECTION_FAILED;
    if (poll == 0) return ERR_TCP_TRANSPORT_CONNECTION_TIMEOUT;
    // A waiting write goes first. The client task outranks the uplink on the same core and
    // would take the turn back before the uplink ever ran, for as long as her audio comes.
    const TickType_t start = xTaskGetTickCount();
    while (atomic_load(&s_writers) > 0 &&
           xTaskGetTickCount() - start < pdMS_TO_TICKS(WRITE_FIRST_MAX_MS)) {
        xSemaphoreTake(s_write_done, pdMS_TO_TICKS(WRITE_FIRST_MAX_MS));
    }
    xSemaphoreTake(s_turn, portMAX_DELAY);
    int r = s_tls_read(t, buf, len, timeout_ms);
    xSemaphoreGive(s_turn);
    return r;
}

static int turn_close(esp_transport_handle_t t) {
    xSemaphoreTake(s_turn, portMAX_DELAY);
    int r = s_tls_close(t);
    xSemaphoreGive(s_turn);
    return r;
}

// The request path of a ws(s) address, query included, as the client would send it.
static char *uri_path(const char *uri) {
    const char *host = strstr(uri, "://");
    host = host ? host + 3 : uri;
    const char *p = strpbrk(host, "/?");
    if (!p) return strdup("/");
    if (*p == '/') return strdup(p);
    char *out = NULL;
    return asprintf(&out, "/%s", p) < 0 ? NULL : out;
}

esp_transport_handle_t ws_tls_transport_new(const char *uri, esp_transport_list_handle_t *list) {
    *list = NULL;
    if (!uri || strncasecmp(uri, "wss://", 6) != 0) return NULL;
    if (!s_turn) {
        s_turn = xSemaphoreCreateMutex();
        s_write_done = xSemaphoreCreateBinary();
        if (!s_turn || !s_write_done) {
            ESP_LOGE(TAG, "no memory for the TLS lock");
            return NULL;
        }
    }

    char *path = NULL;
    esp_transport_list_handle_t l = esp_transport_list_init();
    if (!l) goto fail;
    esp_transport_handle_t tls = esp_transport_ssl_init();
    if (!tls) goto fail;
    esp_transport_list_add(l, tls, "_ssl");   // from here the list frees it
    path = uri_path(uri);
    if (!path) goto fail;
    esp_transport_set_default_port(tls, 443);
    esp_transport_ssl_crt_bundle_attach(tls, esp_crt_bundle_attach);

    if (!s_tls_read) {
        s_tls_connect = tls->_connect;
        s_tls_read = tls->_read;
        s_tls_write = tls->_write;
        s_tls_close = tls->_close;
    }
    tls->_connect = turn_connect;
    tls->_read = turn_read;
    tls->_write = turn_write;
    tls->_close = turn_close;

    esp_transport_handle_t ws = esp_transport_ws_init(tls);
    if (!ws) goto fail;
    esp_transport_list_add(l, ws, "wss");
    esp_transport_set_default_port(ws, 443);
    // As the client sets its own: it answers pings and reads closes itself.
    const esp_transport_ws_config_t ws_cfg = {
        .ws_path = path,
        .propagate_control_frames = true,
    };
    if (esp_transport_ws_set_config(ws, &ws_cfg) != ESP_OK) goto fail;
    free(path);
    *list = l;
    return ws;

fail:
    ESP_LOGE(TAG, "could not build the voice socket's transport");
    free(path);
    if (l) esp_transport_list_destroy(l);
    return NULL;
}

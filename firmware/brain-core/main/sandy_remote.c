// Dev only (ENABLE_REMOTE, `-DSANDY_DEV=1`): signed image upload over HTTP + serial log over TCP.

#include "config.h"
#if ENABLE_REMOTE

#include "sandy_events.h"
#include "sandy_psram.h"
#include "sandy_remote.h"
#include <string.h>
#include <stdarg.h>
#include <errno.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/stream_buffer.h"
#include "freertos/semphr.h"
#include "esp_log.h"
#include "esp_http_server.h"
#include "esp_ota_ops.h"
#include "esp_heap_caps.h"
#include "mbedtls/md.h"
#include "sandy_ota.h"
#include "sandy_wifi.h"
#include "sandy_nvs.h"
#include "sandy_echo_probe.h"
#include "sandy_ota_rules.h"
#include "sandy_voice.h"
#include "config.h"
#include "lwip/sockets.h"

static const char *TAG = "remote";

#ifndef MIN
#define MIN(a, b) ((a) < (b) ? (a) : (b))
#endif

// ─── Remote serial log (TCP, port 3333) ───
#define LOG_PORT       3333
#define LOG_BUF_BYTES  8192

static StreamBufferHandle_t s_logbuf;
static vprintf_like_t       s_old_vprintf;
// Every task logs, and a stream buffer takes one writer at a time: lines from two tasks
// interleaved or corrupted the buffer. The lock also guards the one shared line buffer,
// which keeps 200 bytes off the stack of whichever small task is logging.
static SemaphoreHandle_t    s_log_lock;

// Tee esp_log to UART and a buffer. Always buffered; when full, new lines drop,
// so boot lines survive until a client connects.
static int log_vprintf(const char *fmt, va_list ap) {
    va_list cp;
    va_copy(cp, ap);
    int r = s_old_vprintf ? s_old_vprintf(fmt, ap) : 0;
    // A line that cannot get the lock at once is lost to the remote log only (UART has it).
    if (s_logbuf && s_log_lock && xSemaphoreTake(s_log_lock, pdMS_TO_TICKS(5)) == pdTRUE) {
        static char line[200];
        int n = vsnprintf(line, sizeof(line), fmt, cp);
        if (n > 0) xStreamBufferSend(s_logbuf, line, MIN(n, (int)sizeof(line) - 1), 0);
        xSemaphoreGive(s_log_lock);
    }
    va_end(cp);
    return r;
}

static void log_server_task(void *arg) {
    int srv = socket(AF_INET, SOCK_STREAM, 0);
    int opt = 1;
    setsockopt(srv, SOL_SOCKET, SO_REUSEADDR, &opt, sizeof(opt));
    struct sockaddr_in addr = {
        .sin_family      = AF_INET,
        .sin_port        = htons(LOG_PORT),
        .sin_addr.s_addr = htonl(INADDR_ANY),
    };
    bind(srv, (struct sockaddr *)&addr, sizeof(addr));
    listen(srv, 1);

    for (;;) {
        int c = accept(srv, NULL, NULL);
        if (c < 0) { vTaskDelay(pdMS_TO_TICKS(200)); continue; }
        // Keepalive so a vanished client doesn't wedge this single-client server.
        int ka = 1, idle = 5, intvl = 5, cnt = 3;
        setsockopt(c, SOL_SOCKET,  SO_KEEPALIVE,  &ka,    sizeof(ka));
        setsockopt(c, IPPROTO_TCP, TCP_KEEPIDLE,  &idle,  sizeof(idle));
        setsockopt(c, IPPROTO_TCP, TCP_KEEPINTVL, &intvl, sizeof(intvl));
        setsockopt(c, IPPROTO_TCP, TCP_KEEPCNT,   &cnt,   sizeof(cnt));
        // Keep the buffered boot logs for the new client.
        ESP_LOGI(TAG, "log client connected");
        char buf[256];
        for (;;) {
            size_t n = xStreamBufferReceive(s_logbuf, buf, sizeof(buf), pdMS_TO_TICKS(500));
            if (n > 0) {
                if (send(c, buf, n, 0) < 0) break;
            } else {
                // Peek so a close is noticed without waiting for the next log line.
                char tmp[8];
                int pk = recv(c, tmp, sizeof(tmp), MSG_DONTWAIT | MSG_PEEK);
                if (pk == 0) break;                                       // peer closed
                if (pk < 0 && errno != EWOULDBLOCK && errno != EAGAIN) break;  // socket dead
            }
        }
        close(c);
    }
}

// ─── OTA upload (HTTP) ───
static esp_err_t root_get(httpd_req_t *req) {
    // The flash script matches this marker before sending, so a binary built for
    // another board never reaches the brain. Keep SANDY_BOARD_ID in step with it.
    static char page[240];
    snprintf(page, sizeof(page),
             "<h3>Sandy brain-core &middot; ESP32-S3</h3>"
             "<p>board-id: " SANDY_BOARD_ID "</p>"
             "<p>firmware: " SANDY_FW_VERSION "</p>"
             "<p>Flash (signed): python3 scripts/publish_firmware.py "
             "--flash-lan DEVICE_IP</p>");
    httpd_resp_send(req, page, HTTPD_RESP_USE_STRLEN);
    return ESP_OK;
}

static esp_err_t update_write(httpd_req_t *req);

// Receive timeouts in a row (`recv_wait_timeout`, 20 s each) before an upload is given up.
#define UPLOAD_QUIET_MAX 3

// The echo cancelling waits while flash is written (sandy_voice.h); on success she restarts.
static esp_err_t update_post(httpd_req_t *req) {
    voice_hold_for_update(true);
    const esp_err_t e = update_write(req);
    voice_hold_for_update(false);
    return e;
}

// Only an image the owner signed is taken, the same signature the OTA pull checks: headers
// X-Sandy-Version and X-Sandy-Signature, over "sandy-fw|<version>|<length>|<sha256>"
// (publish_firmware.py --flash-lan). Anyone on the LAN could flash this port before.
static esp_err_t update_write(httpd_req_t *req) {
    char version[24], sig[161];
    if (httpd_req_get_hdr_value_str(req, "X-Sandy-Version", version, sizeof(version)) != ESP_OK ||
        httpd_req_get_hdr_value_str(req, "X-Sandy-Signature", sig, sizeof(sig)) != ESP_OK) {
        httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "unsigned image refused");
        return ESP_FAIL;
    }
    // Every release and its signature can be downloaded by anyone, so a good signature alone
    // would let anyone on the LAN put an old one back: going back has to be asked for.
    char older[4];
    if (version_cmp(version, SANDY_FW_VERSION) < 0 &&
        httpd_req_get_hdr_value_str(req, "X-Sandy-Allow-Older", older, sizeof(older)) != ESP_OK) {
        httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "older than the one running");
        return ESP_FAIL;
    }
    const esp_partition_t *part = esp_ota_get_next_update_partition(NULL);
    if (!part) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "no OTA partition");
        return ESP_FAIL;
    }
    if (req->content_len == 0 || req->content_len > part->size) {
        httpd_resp_send_err(req, HTTPD_400_BAD_REQUEST, "image size");
        return ESP_FAIL;
    }
    ESP_LOGI(TAG, "OTA %s -> %s (%d bytes)", version, part->label, req->content_len);

    esp_ota_handle_t h;
    if (esp_ota_begin(part, req->content_len, &h) != ESP_OK) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "ota_begin failed");
        return ESP_FAIL;
    }

    // PSRAM, only for the upload: not the stack (overflow) nor a static (internal RAM voice needs).
    char *buf = heap_caps_malloc(1460, MALLOC_CAP_SPIRAM);
    mbedtls_md_context_t sh;
    mbedtls_md_init(&sh);
    if (!buf || mbedtls_md_setup(&sh, mbedtls_md_info_from_type(MBEDTLS_MD_SHA256), 0) != 0 ||
        mbedtls_md_starts(&sh) != 0) {
        free(buf); mbedtls_md_free(&sh); esp_ota_abort(h);
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "no buffer");
        return ESP_FAIL;
    }
    int remaining = req->content_len, quiet = 0;
    while (remaining > 0) {
        int r = httpd_req_recv(req, buf, MIN(remaining, 1460));
        // A sender that vanished mid-image would hold her deaf until the power is cut.
        if (r == HTTPD_SOCK_ERR_TIMEOUT && ++quiet < UPLOAD_QUIET_MAX) continue;
        if (r > 0) quiet = 0;
        if (r <= 0 || mbedtls_md_update(&sh, (const unsigned char *)buf, (size_t)r) != 0) {
            free(buf); mbedtls_md_free(&sh); esp_ota_abort(h);
            httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "recv error");
            return ESP_FAIL;
        }
        if (esp_ota_write(h, buf, r) != ESP_OK) {
            free(buf); mbedtls_md_free(&sh); esp_ota_abort(h);
            httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "ota_write failed");
            return ESP_FAIL;
        }
        remaining -= r;
    }
    free(buf);

    unsigned char digest[32];
    char sha[65];
    const bool hashed = mbedtls_md_finish(&sh, digest) == 0;
    mbedtls_md_free(&sh);
    for (int i = 0; i < 32; i++) snprintf(sha + 2 * i, 3, "%02x", digest[i]);
    if (!hashed || !ota_release_signed(version, (long)req->content_len, sha, sig)) {
        esp_ota_abort(h);
        ESP_LOGE(TAG, "OTA %s refused: not signed with the release key", version);
        httpd_resp_send_err(req, HTTPD_403_FORBIDDEN, "bad signature");
        return ESP_FAIL;
    }
    if (esp_ota_end(h) != ESP_OK) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "image invalid");
        return ESP_FAIL;
    }
    if (esp_ota_set_boot_partition(part) != ESP_OK) {
        httpd_resp_send_err(req, HTTPD_500_INTERNAL_SERVER_ERROR, "set_boot failed");
        return ESP_FAIL;
    }
    httpd_resp_sendstr(req, "OK — rebooting into new firmware\n");
    // Flush deferred settings before the restart or they are lost.
    nvs_flush_deferred();
    ESP_LOGI(TAG, "OTA done — rebooting");
    events_note_restart("dev_update");
    vTaskDelay(pdMS_TO_TICKS(400));
    esp_restart();
    return ESP_OK;
}

// The setup page needs port 80 while it is up (sandy_provision.c): it releases this server
// first and resumes it once the network is back. The lock keeps the boot task and the
// setup task from starting or stopping it at the same time.
static httpd_handle_t    s_http;
static SemaphoreHandle_t s_http_lock;
static bool              s_http_released;

static void bind_http(void) {
    httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
    cfg.lru_purge_enable = true;
    cfg.recv_wait_timeout = 20;
    cfg.max_uri_handlers = 12;   // the upload and the echo probe's
    // The upload checks the image's signature on this stack: at the default 4 KB the curve
    // maths ran over the next task's memory and the board fell at the end of every upload.
    cfg.stack_size = 8192;
    if (httpd_start(&s_http, &cfg) != ESP_OK) {
        ESP_LOGE(TAG, "httpd start failed");
        s_http = NULL;
        return;
    }
    httpd_uri_t root = { .uri = "/",       .method = HTTP_GET,  .handler = root_get };
    httpd_uri_t upd  = { .uri = "/update", .method = HTTP_POST, .handler = update_post };
    httpd_register_uri_handler(s_http, &root);
    httpd_register_uri_handler(s_http, &upd);
#if ENABLE_ECHO_PROBE
    echo_probe_register(s_http);
#endif
}

static void start_http(void) {
    // Wait for an address: wifi_sandy_start() returns before association, and a
    // server bound too early answered nothing.
    for (int i = 0; i < 120 && !wifi_sandy_is_connected(); i++) {
        if (i % 20 == 0) ESP_LOGW(TAG, "http: waiting for an IP before binding");
        vTaskDelay(pdMS_TO_TICKS(500));
    }
    if (!wifi_sandy_is_connected()) {
        ESP_LOGE(TAG, "http: no IP after 60s — remote flashing waits for the network");
        return;
    }
    xSemaphoreTake(s_http_lock, portMAX_DELAY);
    if (!s_http && !s_http_released) bind_http();
    xSemaphoreGive(s_http_lock);
}

void remote_http_release(void) {
    if (!s_http_lock) { s_http_released = true; return; }   // before init: nothing bound yet
    xSemaphoreTake(s_http_lock, portMAX_DELAY);
    s_http_released = true;
    if (s_http) {
        httpd_stop(s_http);
        s_http = NULL;
        ESP_LOGW(TAG, "remote flashing paused — the setup page needs port 80");
    }
    xSemaphoreGive(s_http_lock);
}

void remote_http_resume(void) {
    if (!s_http_lock) { s_http_released = false; return; }
    xSemaphoreTake(s_http_lock, portMAX_DELAY);
    s_http_released = false;
    if (!s_http && wifi_sandy_is_connected()) {
        bind_http();
        if (s_http) ESP_LOGI(TAG, "remote flashing back on port 80");
    }
    xSemaphoreGive(s_http_lock);
}

static void http_task(void *arg) {
    (void)arg;
    start_http();
    vTaskDelete(NULL);
}

esp_err_t remote_init(void) {
    // The bytes in PSRAM, to spare internal RAM; the control block here (sandy_psram.h).
    static StaticStreamBuffer_t log_ctl;
    s_logbuf = psram_stream_new(LOG_BUF_BYTES, &log_ctl);
    s_log_lock = xSemaphoreCreateMutex();
    s_http_lock = xSemaphoreCreateMutex();
    s_old_vprintf = esp_log_set_vprintf(log_vprintf);
    // Stack in PSRAM (no flash access). The name "logsrv" is load-bearing:
    // publish_firmware.py checks retail images leave it out.
    if (xTaskCreateWithCaps(log_server_task, "logsrv", 4096, NULL, 4, NULL,
                            MALLOC_CAP_SPIRAM) != pdPASS) {
        xTaskCreate(log_server_task, "logsrv", 4096, NULL, 4, NULL);
    }
    // Own task so waiting for an address doesn't hold up boot. Small stack (internal RAM).
    xTaskCreate(http_task, "http_up", 2560, NULL, 4, NULL);
    ESP_LOGI(TAG, "remote ready — signed OTA: http://<ip>/update   logs: nc <ip> %d", LOG_PORT);
    return ESP_OK;
}

#endif // ENABLE_REMOTE

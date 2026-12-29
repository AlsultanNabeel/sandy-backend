#include "sandy_link.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "cJSON.h"
#include "esp_crt_bundle.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_random.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "esp_transport.h"
#include "esp_transport_ssl.h"
#include "esp_transport_tcp.h"
#include "esp_transport_ws.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "mbedtls/platform_util.h"

#include "config.h"
#include "sandy_audio_ctl.h"
#include "sandy_range.h"
#include "sandy_clock.h"
#include "sandy_commands.h"
#include "sandy_events.h"
#include "sandy_face.h"
#include "sandy_health.h"
#include "sandy_identity.h"
#include "sandy_net_busy.h"
#include "sandy_reach.h"
#include "sandy_status.h"
#include "sandy_types.h"
#include "sandy_voice.h"
#include "sandy_wifi.h"

static const char *TAG = "link";

#define LINK_PATH         "/robot"
#define RX_MAX            (32 * 1024)   // a piece of a picture is about 8 KB
#define TX_MAX            2560
#define CONNECT_MS        10000
#define IO_MS             3000          // a send waits this up to three times: under the watchdog's ten
#define POLL_MS           250
#define AUTH_WAIT_MS      15000
#define NET_WAIT_MS       10000         // lets another handshake finish first
#define BACKOFF_MIN_MS    2000
#define BACKOFF_MAX_MS    60000

// One task owns the socket and its TLS session: it alone reads, writes and closes. Others
// hand it whole frames through the queue.
static esp_transport_handle_t s_ws;
static QueueHandle_t s_outbox;          // char *, whole JSON frames in PSRAM
static volatile bool s_up;              // auth_ok came on the link open now
static volatile bool s_limited;         // and nobody paired her
static char *s_rx, *s_tx;               // PSRAM

typedef enum {
    END_LOST,      // no connection, refused, or it dropped: back off
    END_AGAIN,     // asked to open again (paired, released, a new key): at once
    END_RESTART,   // the server is going down: in a few seconds
} link_end_t;

static int64_t now_ms(void) { return esp_timer_get_time() / 1000; }

// ─── Out ───

static bool send_text(char *text, int len) {
    // The transport masks the text where it stands and puts it back.
    const int sent = esp_transport_ws_send_raw(
        s_ws, WS_TRANSPORT_OPCODES_TEXT | WS_TRANSPORT_OPCODES_FIN, text, len, IO_MS);
    if (sent == len) return true;
    ESP_LOGW(TAG, "a send failed (%d of %d)", sent, len);
    return false;
}

// SSIDs can hold quotes and backslashes; worst case doubles 32 bytes.
static void json_escape(const char *in, char *out, size_t cap) {
    size_t k = 0;
    for (; in && *in && k + 2 < cap; in++) {
        const unsigned char c = (unsigned char)*in;
        if (c < 0x20) continue;                 // control bytes: drop, don't escape
        if (c == '"' || c == '\\') out[k++] = '\\';
        out[k++] = (char)c;
    }
    out[k] = '\0';
}

// How she is now: `beat` every LINK_BEAT_MS. `info` once as the link opens adds what does not
// change while it is open: her parts, her version, her network.
static bool send_state(bool info) {
    enum { HEALTH_CAP = 768 };
    char *health = heap_caps_malloc(HEALTH_CAP, MALLOC_CAP_SPIRAM);
    if (!health) return true;   // no memory for this one; the next may have it
    if (health_json(health, HEALTH_CAP) < 0) {
        ESP_LOGW(TAG, "health members do not fit — sent without them");
        snprintf(health, HEALTH_CAP, "\"safe\":%s", health_safe_mode() ? "true" : "false");
    }
    int n = snprintf(s_tx, TX_MAX,
        "{\"type\":\"%s\",\"uptime\":%lld,\"heap\":%lu,\"mood\":%d,"
        "\"mic_l\":%d,\"mic_r\":%d,\"mic_l_gain\":%d,\"mic_r_gain\":%d,"
        "\"mic_l_muted\":%s,\"mic_r_muted\":%s,\"volume\":%d,\"rssi\":%d,%s",
        info ? "info" : "beat", esp_timer_get_time() / 1000000LL,
        (unsigned long)esp_get_free_heap_size(), (int)g_current_mood,
        mic_get_level(MIC_LEFT), mic_get_level(MIC_RIGHT),
        mic_get_gain(MIC_LEFT), mic_get_gain(MIC_RIGHT),
        mic_is_muted(MIC_LEFT) ? "true" : "false", mic_is_muted(MIC_RIGHT) ? "true" : "false",
        spk_get_volume(), wifi_sandy_rssi(), health);
    free(health);
#if ENABLE_RANGE
    if (range_fitted() && n > 0 && n < TX_MAX)
        n += snprintf(s_tx + n, TX_MAX - n, ",\"near_on\":%s", range_is_on() ? "true" : "false");
#endif
#if ENABLE_FACE
    if (n > 0 && n < TX_MAX)
        n += snprintf(s_tx + n, TX_MAX - n, ",\"new_look_on\":%s", face_new_look() ? "true" : "false");
#endif
    if (info && n > 0 && n < TX_MAX) {
        char ssid[2 * 32 + 1];
        json_escape(wifi_sandy_ssid(), ssid, sizeof(ssid));
        n += snprintf(s_tx + n, TX_MAX - n,
            ",\"ip\":\"%s\",\"ssid\":\"%s\",\"board\":\"" SANDY_BOARD_ID "\","
            "\"firmware_version\":\"" SANDY_FW_VERSION "\",\"capabilities\":%s,\"outputs\":%s",
            wifi_sandy_ip(), ssid, commands_capabilities_json(), commands_outputs_json());
    }
    // Clipped JSON gets dropped whole by the server.
    if (n < 0 || n + 2 > TX_MAX) {
        ESP_LOGE(TAG, "the %s is %d bytes, room for %d — not sent", info ? "info" : "beat", n, TX_MAX);
        return true;
    }
    s_tx[n++] = '}';
    s_tx[n] = '\0';
    return send_text(s_tx, n);
}

static bool send_event(const char *json) {
    health_feed();
    const int n = snprintf(s_tx, TX_MAX, "{\"type\":\"event\",\"e\":%s}", json);
    return n > 0 && n < TX_MAX && send_text(s_tx, n);
}

bool link_send_ir(const char *code) {
    if (!code || !s_outbox || !s_up || s_limited) return false;
    const size_t cap = strlen(code) + 32;
    char *frame = heap_caps_malloc(cap, MALLOC_CAP_SPIRAM);
    if (!frame) return false;
    snprintf(frame, cap, "{\"type\":\"ir\",\"code\":\"%s\"}", code);   // digits and commas only
    if (xQueueSend(s_outbox, &frame, 0) == pdTRUE) return true;
    free(frame);
    return false;
}

static bool send_outbox(void) {
    char *frame;
    bool ok = true;
    while (ok && xQueueReceive(s_outbox, &frame, 0) == pdTRUE) {
        health_feed();
        ok = send_text(frame, (int)strlen(frame));
        free(frame);
    }
    return ok;
}

// What waited for a link that is gone is old news.
static void drop_outbox(void) {
    char *frame;
    while (xQueueReceive(s_outbox, &frame, 0) == pdTRUE) free(frame);
}

// ─── In ───

static int s_cmd_id;        // the command being run
static bool s_ack_failed;   // its ack could not be sent: the link is gone

static void ack(bool ok) {
    char text[64];
    const int n = snprintf(text, sizeof(text), "{\"type\":\"ack\",\"id\":%d,\"ok\":%s}",
                           s_cmd_id, ok ? "true" : "false");
    if (!send_text(text, n)) s_ack_failed = true;
}

// One whole message, or 0 when none came within POLL_MS, or -1 when the link is gone.
static int read_message(void) {
    const int ready = esp_transport_poll_read(s_ws, POLL_MS);
    if (ready < 0) return -1;
    if (ready == 0) return 0;
    int len = 0, in_frame = 0;
    for (;;) {
        health_feed();
        const int n = esp_transport_read(s_ws, s_rx + len, RX_MAX - len, IO_MS);
        if (n < 0) return -1;
        if (n == 0) {
            // A ping or a close, answered inside the transport; or a message that stopped
            // half way, which leaves nothing after it readable.
            return len ? -1 : 0;
        }
        len += n;
        in_frame += n;
        if (in_frame >= esp_transport_ws_get_read_payload_len(s_ws)) {
            if (esp_transport_ws_get_fin_flag(s_ws)) break;
            in_frame = 0;
        }
        if (len >= RX_MAX) {
            ESP_LOGW(TAG, "a message over %d bytes — starting over", RX_MAX);
            return -1;
        }
    }
    s_rx[len] = '\0';
    return len;
}

static void on_error(const char *code) {
    ESP_LOGW(TAG, "the server refused the link: %s", code);
    if (!strcmp(code, "key_unknown")) {
        voice_key_store(NULL);           // revoked: the shared key next, and a new one comes
    } else if (!strcmp(code, "replay")) {
        clock_refuse();                  // our time is off, not our key
    } else if (!strcmp(code, "rekey_needed")) {
        status_set(SANDY_PART_IDENTITY, SANDY_ST_REKEY);
    }
}

// ─── One link, from its connection to its end ───

static esp_transport_list_handle_t transport_new(const char *uri) {
    const bool tls = strncmp(uri, "ws://", 5) != 0;
    esp_transport_list_handle_t list = esp_transport_list_init();
    if (!list) return NULL;
    esp_transport_handle_t base = tls ? esp_transport_ssl_init() : esp_transport_tcp_init();
    if (!base) goto fail;
    esp_transport_list_add(list, base, "_base");   // from here the list frees it
    if (tls) esp_transport_ssl_crt_bundle_attach(base, esp_crt_bundle_attach);
    esp_transport_handle_t ws = esp_transport_ws_init(base);
    if (!ws) goto fail;
    esp_transport_list_add(list, ws, "_ws");
    esp_transport_ws_set_path(ws, LINK_PATH);
    s_ws = ws;
    return list;
fail:
    esp_transport_list_destroy(list);
    return NULL;
}

// "wss://host[:port]/voice" → host and port.
static bool server_address(char *host, size_t cap, int *port) {
    const char *u = identity()->voice_uri;
    const char *p = strstr(u, "://");
    if (!p) return false;
    p += 3;
    const size_t n = strcspn(p, ":/");
    if (n == 0 || n >= cap) return false;
    memcpy(host, p, n);
    host[n] = '\0';
    *port = p[n] == ':' ? atoi(p + n + 1) : (strncmp(u, "ws://", 5) ? 443 : 80);
    return *port > 0;
}

static bool open_link(void) {
    char host[96], hello[256];
    int port;
    if (!server_address(host, sizeof(host), &port)) return false;
    if (esp_transport_connect(s_ws, host, port, CONNECT_MS) < 0) return false;
    const int status = esp_transport_ws_get_upgrade_request_status(s_ws);
    if (status != 101) {
        ESP_LOGW(TAG, "the server answered %d", status);
        return false;
    }
    const int n = voice_hello(hello, sizeof(hello), "");
    return n > 0 && send_text(hello, n);
}

static bool s_was_up;    // up once since boot: a later link is a comeback

static void on_auth_ok(const cJSON *m, bool *again) {
    reach_mark();
    s_limited = cJSON_IsTrue(cJSON_GetObjectItemCaseSensitive(m, "limited"));
    if (!s_limited) status_set(SANDY_PART_IDENTITY, SANDY_ST_OK);   // paired, and her key is good
    // Her own key: open again with it, which is how the server knows she has it.
    const cJSON *key = cJSON_GetObjectItemCaseSensitive(m, "device_key");
    if (cJSON_IsString(key) && voice_key_store(key->valuestring)) *again = true;
    if (cJSON_IsString(key)) mbedtls_platform_zeroize(key->valuestring, strlen(key->valuestring));
    if (*again) return;
    if (s_was_up) events_add("wifi", "server_back", NULL);
    s_was_up = true;
    s_up = true;
    ESP_LOGI(TAG, "open%s; least free heap so far: %u internal, %u in all",
             s_limited ? " (not paired: pairing only)" : "",
             (unsigned)heap_caps_get_minimum_free_size(MALLOC_CAP_INTERNAL),
             (unsigned)esp_get_minimum_free_heap_size());
}

// `*steady` once it has lasted a whole beat: only then does the backoff start over.
static link_end_t hold_link(bool *steady) {
    char ip[16];
    snprintf(ip, sizeof(ip), "%s", wifi_sandy_ip());
    const int64_t opened = now_ms();
    int64_t heard = opened, beat_at = 0, events_at = 0;
    for (;;) {
        health_feed();
        const int got = read_message();
        const int64_t now = now_ms();
        if (got < 0) return END_LOST;
        // Another network, or none: this socket is dead and would say so only much later.
        if (!wifi_sandy_is_connected() || strcmp(ip, wifi_sandy_ip()) != 0) return END_LOST;
        if (got > 0) {
            heard = now;
            cJSON *m = cJSON_ParseWithLength(s_rx, got);
            const cJSON *t = m ? cJSON_GetObjectItemCaseSensitive(m, "type") : NULL;
            const char *type = cJSON_IsString(t) ? t->valuestring : "";
            link_end_t end = END_LOST;
            bool over = false, again = false;
            if (!strcmp(type, "auth_ok")) {
                on_auth_ok(m, &again);
                if (again) { over = true; end = END_AGAIN; }
                else if (!send_state(true)) over = true;
                beat_at = events_at = now;
            } else if (!strcmp(type, "error")) {
                const cJSON *code = cJSON_GetObjectItemCaseSensitive(m, "msg");
                on_error(cJSON_IsString(code) ? code->valuestring : "");
                over = true;
            } else if (!strcmp(type, "renew")) {
                over = true;
                end = END_AGAIN;
            } else if (!strcmp(type, "restart")) {
                over = true;
                end = END_RESTART;
            } else if (!strcmp(type, "beat")) {
                reach_mark();
                *steady = true;
            } else if (!strcmp(type, "cmd") && s_up) {
                const cJSON *id = cJSON_GetObjectItemCaseSensitive(m, "id");
                const cJSON *ch = cJSON_GetObjectItemCaseSensitive(m, "ch");
                const cJSON *v = cJSON_GetObjectItemCaseSensitive(m, "v");
                if (cJSON_IsNumber(id) && cJSON_IsString(ch) && cJSON_IsString(v)) {
                    s_cmd_id = id->valueint;
                    s_ack_failed = false;
                    // Some take seconds on purpose (an erase, an IR code still going out).
                    health_unwatch();
                    commands_run(ch->valuestring, v->valuestring, s_limited, ack);
                    health_watch();
                    over = s_ack_failed;
                }
            }
            cJSON_Delete(m);
            if (over) return end;
        }
        if (!s_up) {
            if (now - opened > AUTH_WAIT_MS) return END_LOST;
            continue;
        }
        if (now - heard > LINK_DEAD_MS) {
            ESP_LOGW(TAG, "nothing from the server for %d s", LINK_DEAD_MS / 1000);
            return END_LOST;
        }
        health_feed();
        if (!send_outbox()) return END_LOST;
        if (now - beat_at >= LINK_BEAT_MS) {
            beat_at = now;
            health_feed();
            if (!send_state(false)) return END_LOST;
        }
        // A few at a time: the server keeps sixty a minute per board, and a boot has a burst.
        if (!s_limited && now - events_at >= LINK_EVENTS_MS) {
            events_at = now;
            events_flush(send_event, LINK_EVENTS_EACH);
        }
    }
}

static link_end_t one_link(bool *steady) {
    *steady = false;
    link_end_t end = END_LOST;
    esp_transport_list_handle_t list = transport_new(identity()->voice_uri);
    if (!list) {
        ESP_LOGE(TAG, "no memory for the link's transport");
        return end;
    }
    if (open_link()) {
        health_watch();
        end = hold_link(steady);
        health_unwatch();
    }
    if (s_up && end == END_LOST) events_add("wifi", "server_lost", NULL);
    s_up = false;
    esp_transport_close(s_ws);
    s_ws = NULL;
    esp_transport_list_destroy(list);
    drop_outbox();
    return end;
}

// ─── The task ───

// A quarter either way at random, so many robots never come back in step.
static uint32_t jitter(uint32_t ms) {
    const uint32_t quarter = ms / 4;
    return ms - quarter + (quarter ? esp_random() % (2 * quarter) : 0);
}

static void link_task(void *arg) {
    (void)arg;
    // Late: a TLS handshake on top of the boot browned out weak supplies.
    vTaskDelay(pdMS_TO_TICKS(LINK_START_MS));
    uint32_t backoff = 0;
    for (;;) {
        // The hello carries the time, and the server takes it within thirty seconds.
        while (!wifi_sandy_is_connected() || !clock_ok()) vTaskDelay(pdMS_TO_TICKS(500));
        // A call or an update opening right now goes first; one already open does not matter.
        for (int waited = 0; net_owner() != NET_OWNER_NONE && waited < NET_WAIT_MS; waited += 500) {
            vTaskDelay(pdMS_TO_TICKS(500));
        }
        bool steady;
        const link_end_t end = one_link(&steady);
        if (steady) backoff = 0;
        uint32_t wait;
        if (end == END_AGAIN) {
            wait = 500;
        } else if (end == END_RESTART) {
            wait = jitter(4000);
        } else {
            backoff = backoff ? backoff * 2 : BACKOFF_MIN_MS;
            if (backoff > BACKOFF_MAX_MS) backoff = BACKOFF_MAX_MS;
            wait = jitter(backoff);
        }
        ESP_LOGI(TAG, "closed — opening again in %lu ms", (unsigned long)wait);
        vTaskDelay(pdMS_TO_TICKS(wait));
    }
}

esp_err_t link_start(void) {
    if (!identity_complete()) return ESP_ERR_INVALID_STATE;
    s_outbox = xQueueCreate(4, sizeof(char *));
    s_rx = heap_caps_malloc(RX_MAX + 1, MALLOC_CAP_SPIRAM);
    s_tx = heap_caps_malloc(TX_MAX, MALLOC_CAP_SPIRAM);
    if (!s_outbox || !s_rx || !s_tx) return ESP_ERR_NO_MEM;
    // Internal stack: a command may write to flash, which shuts PSRAM out meanwhile.
    return xTaskCreate(link_task, "link", LINK_STACK, NULL, 4, NULL) == pdPASS ? ESP_OK
                                                                               : ESP_ERR_NO_MEM;
}

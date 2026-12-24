// The socket of a call or of the radio: opened and closed here, its events, and where her audio
// lands (the speaker's buffer, or the radio's).

#include "sandy_voice.h"
#include "sandy_voice_priv.h"
#include "sandy_events.h"
#include "sandy_identity.h"
#include "sandy_wifi.h"
#include "sandy_ws_tls.h"

#include <string.h>

#include "esp_crt_bundle.h"
#include "esp_heap_caps.h"
#include "esp_log.h"

static const char *TAG = "voice";

esp_websocket_client_handle_t s_client;
SemaphoreHandle_t s_ws_mutex;  // guards s_client create/send/destroy

volatile bool s_authed;
_Atomic int64_t s_last_rx_audio_ms;  // last time we got Sandy's audio

// The longest wait between two pieces of her audio inside one reply, this call (the socket
// task's; 0 until a reply's second piece).
volatile int32_t s_call_wait_max_ms;
int64_t  s_rx_piece_ms;               // the socket task's: when the last piece came

volatile bool s_server_closed; // the server closed the socket cleanly: the call is over

// Set by each auth_ok of a call, taken by the next disconnect: one link_dropped event per
// drop, not one per failed reconnect after it, and not lost when the uplink saw the socket
// gone first (ws_tx_task clears s_authed before the event comes).
_Atomic bool s_drop_due;

// The call's hello, or the radio's.
static int build_hello(char *out, size_t out_len) {
    return voice_hello(out, out_len, RADIO_SOCKET() ? ",\"caps\":[\"listen\"],\"mode\":\"radio\""
                                                    : ",\"caps\":[\"listen\"]");
}

// A control message, assembled from its pieces before it is read: the server may split
// it into frames (continuations) or the client into events. PSRAM, from voice_task.
char *s_rx_text;
static int   s_rx_text_len;
static bool  s_rx_text_over;     // longer than RX_TEXT_MAX: dropped whole
static uint8_t s_rx_op;          // 0x1 text or 0x2 audio: what a continuation continues

// The socket's last error, from the client's task, for the event that ends the call or the
// radio (sandy_events.h): which side broke the link. 16 Dec 2026, his logs: the radio dropped
// twice with the server's router seeing a bad TLS record from her; an mbedtls -0x7180 here
// is a record that came in damaged (she then sends the alert the router reports), a write or
// socket error is her own send. Cleared when a socket opens.
static portMUX_TYPE s_ws_err_mux = portMUX_INITIALIZER_UNLOCKED;
static char s_ws_err[96];

static void ws_err_keep(const esp_websocket_event_data_t *ev) {
    const esp_websocket_error_codes_t *e = &ev->error_handle;
    char d[sizeof(s_ws_err)];
    snprintf(d, sizeof(d), "type %d tls 0x%x mbedtls -0x%04x errno %d", (int)e->error_type,
             (unsigned)e->esp_tls_last_esp_err, (unsigned)(-e->esp_tls_stack_err),
             e->esp_transport_sock_errno);
    portENTER_CRITICAL(&s_ws_err_mux);
    memcpy(s_ws_err, d, sizeof(d));
    portEXIT_CRITICAL(&s_ws_err_mux);
    ESP_LOGW(TAG, "socket error: %s", d);
}

void ws_err_take(char *out, size_t cap) {
    char d[sizeof(s_ws_err)];
    portENTER_CRITICAL(&s_ws_err_mux);
    memcpy(d, s_ws_err, sizeof(d));
    s_ws_err[0] = '\0';
    portEXIT_CRITICAL(&s_ws_err_mux);
    d[sizeof(d) - 1] = '\0';
    snprintf(out, cap, "%s", d);   // formatted with interrupts on
}

// A live call's link just dropped: kept as an event (sandy_events.h) with what the socket was
// doing, so the next LINK LOST names its cause with no cable. 20 Dec 2026: it came mostly as
// her reply began. "hold"/"wait": the longest a read held the TLS session and a write waited
// for it; then the call that failed; "rssi"; "aud": ms since her audio last came (small:
// she was speaking); "heap": internal KB free.
static void link_drop_event(void) {
    char tls[64];
    ws_tls_report(tls, sizeof(tls));
    int64_t aud = s_last_rx_audio_ms ? now_ms() - s_last_rx_audio_ms : -1;
    if (aud > 99999) aud = 99999;
    char d[96];
    snprintf(d, sizeof(d), "%s rssi %d aud %d heap %u", tls, wifi_sandy_rssi(), (int)aud,
             (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024));
    events_add("call", "link_dropped", d);
}

static void on_ws_event(void *arg, esp_event_base_t base, int32_t id, void *event_data) {
    esp_websocket_event_data_t *ev = (esp_websocket_event_data_t *)event_data;
    switch (id) {
    case WEBSOCKET_EVENT_ERROR:
        if (ev) ws_err_keep(ev);
        break;
    case WEBSOCKET_EVENT_CONNECTED: {
        char hello[256];
        int n = build_hello(hello, sizeof(hello));
        if (n <= 0) {
            ESP_LOGE(TAG, "hello does not fit — check the device id");
            break;
        }
        // ev->client: s_client may already be the next session's. Bounded wait so a
        // stalled socket can't freeze the WS task.
        if (esp_websocket_client_send_text(ev->client, hello, n, pdMS_TO_TICKS(3000)) < 0) {
            ESP_LOGE(TAG, "hello could not be sent — the client will reconnect");
        } else {
            ESP_LOGI(TAG, "connected, sent hello");
        }
        break;
    }
    case WEBSOCKET_EVENT_DATA:
        // A new frame says what it is; a continuation (0x0) continues the last one.
        if ((ev->op_code == 0x1 || ev->op_code == 0x2) && ev->payload_offset == 0) {
            s_rx_op = ev->op_code;
            if (s_rx_op == 0x1) { s_rx_text_len = 0; s_rx_text_over = false; }
        } else if (ev->op_code != 0x0 && ev->op_code != 0x1 && ev->op_code != 0x2) {
            break;                 // ping, pong, close: not ours to read
        }
        if (s_rx_op == 0x1) {      // a control message, possibly in pieces
            if (!s_rx_text) break;
            if (s_rx_text_len + ev->data_len > RX_TEXT_MAX) s_rx_text_over = true;
            if (!s_rx_text_over && ev->data_len > 0) {
                memcpy(s_rx_text + s_rx_text_len, ev->data_ptr, ev->data_len);
                s_rx_text_len += ev->data_len;
            }
            const bool last_piece = ev->fin &&
                                    ev->payload_offset + ev->data_len >= ev->payload_len;
            if (!last_piece) break;
            s_rx_op = 0;
            if (s_rx_text_over) ESP_LOGW(TAG, "control message over %d bytes dropped", RX_TEXT_MAX);
            else on_ws_text(s_rx_text, s_rx_text_len);
        } else if (s_rx_op == 0x2) {  // audio, a frame or its continuation
            if (ev->data_len > 0) s_last_rx_any_ms = now_ms();
#if SANDY_RADIO
            if (s_radio_active) {
                if (ev->data_len > 0) radio_rx((const uint8_t *)ev->data_ptr, (size_t)ev->data_len);
                break;
            }
#endif
            if (ev->data_len > 0 && !rx_muted(&s_rx, now_ms()) &&
                xSemaphoreTake(s_spk_wr_lock, pdMS_TO_TICKS(50)) == pdTRUE) {
                const int64_t t_piece = now_ms();
                // Inside a reply, the time since its last piece: a long one is a gap she plays.
                if (s_rx.turn_open && s_rx_piece_ms && t_piece - s_rx_piece_ms > s_call_wait_max_ms) {
                    s_call_wait_max_ms = (int32_t)(t_piece - s_rx_piece_ms);
                }
                s_rx_piece_ms = t_piece;
                s_last_rx_audio_ms = t_piece;
                s_rx.turn_open = true;
                s_working_since = 0;   // her answer is here: the tool is done
                s_spk_rx_bytes += (uint32_t)ev->data_len;
                const rx_cut_t cut = rx_cut(&s_rx, (const uint8_t *)ev->data_ptr,
                                            (size_t)ev->data_len);
                if (cut.has_pair) {
                    if (xStreamBufferSpacesAvailable(s_spk_stream) >= 2) {
                        xStreamBufferSend(s_spk_stream, cut.pair, 2, 0);
                    } else {
                        s_spk_drop_bytes += 2;
                    }
                }
                size_t space = xStreamBufferSpacesAvailable(s_spk_stream) & ~(size_t)1;
                size_t n = cut.len < space ? cut.len : space;
                xStreamBufferSend(s_spk_stream, cut.body, n, 0);
                if (n < cut.len) s_spk_drop_bytes += cut.len - n;
                xSemaphoreGive(s_spk_wr_lock);
            } else if (ev->data_len > 0 && !rx_muted(&s_rx, now_ms())) {
                // A local sound held the buffer: drop and count this fragment rather than wait.
                s_spk_drop_bytes += (uint32_t)ev->data_len;
            }
        }
        break;
    case WEBSOCKET_EVENT_CLOSED:
        // A clean close from the server (its watchdog, an error it sent first): the client
        // does not reconnect after one, so waiting the reconnect grace was fifteen seconds
        // of "listening" to nobody. The session manager ends the call (not this task: it
        // would destroy the client from inside its own task).
        s_authed = false;
        if (s_session_active) s_server_closed = true;
#if SANDY_RADIO
        if (s_radio_active) s_radio_dropped = true;
#endif
        ESP_LOGW(TAG, "the server closed the call");
        break;
    case WEBSOCKET_EVENT_DISCONNECTED: {
        s_authed = false;
        if (atomic_exchange(&s_drop_due, false)) link_drop_event();
        // Stalled upload dropped the link; the client reconnects itself, so the
        // session manager waits instead of hanging up.
        if (s_session_active && !s_link_lost_ms) s_link_lost_ms = now_ms();
#if SANDY_RADIO
        if (s_radio_active) {
            // No auto-reconnect on its socket (ws_open): the session manager opens it again, and
            // no call was on, so her face says nothing of one.
            s_radio_dropped = true;
            ESP_LOGW(TAG, "the radio's socket disconnected");
            break;
        }
#endif
        // After this call's auth_ok: a dropped link. Before it: the server was never reached
        // (the call is marked open as soon as the socket starts, so that was no test).
        status_set(SANDY_PART_LINK, s_call_authed ? SANDY_ST_LINK_DROPPED : SANDY_ST_NO_SERVER);
        ESP_LOGW(TAG, "disconnected");
        break;
    }
    default:
        break;
    }
}

// The voice socket's own transports (sandy_ws_tls.c), freed after the client that used them.
static esp_transport_list_handle_t s_ws_transports;
static void ws_transports_free(void) {
    if (s_ws_transports) esp_transport_list_destroy(s_ws_transports);
    s_ws_transports = NULL;
}

// Fresh WS client per session (stop()+start() failed to reconnect); s_ws_mutex
// keeps mic_send() off a client being torn down.
bool ws_open(void) {
    char stale[96];
    ws_err_take(stale, sizeof(stale));   // the last socket's
    esp_websocket_client_config_t cfg = {
        // The radio's socket: a drop is the session manager's to retry (3, 10, 30 s).
        .disable_auto_reconnect = RADIO_SOCKET(),
        .uri = identity()->voice_uri,
        .crt_bundle_attach = esp_crt_bundle_attach,
        .buffer_size = 8192,
        // Above LVGL/housekeeping (5), below the audio pair (8/9).
        .task_prio = 7,
        .reconnect_timeout_ms = 5000,
        .network_timeout_ms = 10000,
        // The library's 4 KB ran out on a read error (TLS error path, 164 bytes left) and
        // panicked her mid-call.
        .task_stack = 6144,
        // Core 0, with Wi-Fi: decrypting her audio on core 1 left the echo cancelling behind.
        .task_core_id_set = true,
        .task_core_id = 0,
    };
    xSemaphoreTake(s_ws_mutex, portMAX_DELAY);
    // A write that raced the last close leaves a few ms behind: not this call's.
    tx_stream_drain();
    // Our uplink writes while the client task reads: one TLS session, so every call into it
    // takes a turn (sandy_ws_tls.c). The client does not free a transport it was given.
    cfg.ext_transport = ws_tls_transport_new(cfg.uri, &s_ws_transports);
    s_client = esp_websocket_client_init(&cfg);
    if (s_client) {
        esp_websocket_register_events(s_client, WEBSOCKET_EVENT_ANY, on_ws_event, NULL);
        if (esp_websocket_client_start(s_client) != ESP_OK) {
            esp_websocket_client_destroy(s_client);
            s_client = NULL;
        }
    }
    if (!s_client) ws_transports_free();
    bool ok = s_client != NULL;
    xSemaphoreGive(s_ws_mutex);
    if (!ok) ESP_LOGE(TAG, "ws open failed");
    return ok;
}

void ws_close(void) {
    s_authed = false;
    s_drop_due = false;   // our own close: not a dropped link
    xSemaphoreTake(s_ws_mutex, portMAX_DELAY);
    if (s_client) {
        // Send a close frame so the server ends the paid Gemini session now; bounded.
        if (!esp_websocket_client_is_connected(s_client) ||
            esp_websocket_client_close(s_client, pdMS_TO_TICKS(1500)) != ESP_OK) {
            esp_websocket_client_stop(s_client);
        }
        esp_websocket_client_destroy(s_client);
        s_client = NULL;
    }
    ws_transports_free();   // after the client: its task used them until destroy
    s_tx_protected = 0;
    s_preroll_due = false;
    rx_new_socket(&s_rx);   // no end_turn will come for a reply cut off with the call
    // Clear again after teardown: a late auth_ok can land during stop().
    s_authed = false;
    // Drop audio queued from the call that just ended.
    tx_stream_drain();
    if (s_tx_drop_bytes) {
        ESP_LOGW(TAG, "uplink dropped %u bytes this session (link too slow)",
                 (unsigned)s_tx_drop_bytes);
        s_tx_drop_bytes = 0;
    }
    xSemaphoreGive(s_ws_mutex);
}

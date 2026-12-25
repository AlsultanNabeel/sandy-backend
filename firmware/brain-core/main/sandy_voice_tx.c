// The uplink: his audio waits here and one task writes it to the socket, so a slow link holds up
// nothing that hears or plays.

#include "sandy_voice_priv.h"
#include "sandy_health.h"
#include "sandy_wifi.h"

#include "freertos/task.h"

#include "esp_heap_caps.h"
#include "esp_log.h"

static const char *TAG = "voice";

StreamBufferHandle_t s_tx_stream;    // mic audio waiting to go up
volatile uint32_t s_tx_drop_bytes;   // uplink too far behind

// Someone talked over her: the uplink task tells the server before the next audio.
volatile bool s_barge_pending;

// Preroll bytes still queued, which the uplink must not trim as stale (the question said with
// the wake word). proc_task adds, the uplink task takes away.
_Atomic uint32_t s_tx_protected;

#define TX_CHUNK_BYTES         4096
// Own task, so waiting out a stall costs nothing real-time. As long as the link's own
// network_timeout_ms: a write that gave up sooner (4 s until 0.13.20) dropped the link
// (esp_websocket_client takes any failed write for a dead one) while its reads still
// waited, most often as her reply began and her audio filled the air.
#define TX_SEND_TIMEOUT_MS     10000
// Backlog of 2 s: the link isn't keeping up.
#define TX_BACKLOG_WARN_BYTES  (TX_STREAM_BYTES / 2)
// Hysteresis: must fall to 1/8 to clear, or the status flaps mid-sentence.
#define TX_BACKLOG_CLEAR_BYTES (TX_STREAM_BYTES / 8)
// Must stay bad this long before she says anything.
#define TX_BACKLOG_WARN_MS     3000
// Once said, it stands at least this long.
#define TX_BACKLOG_HOLD_MS     5000

// تحت هالرقم الوصلة اللاسلكية ما بتحمل صوت حيّ؛ فوقه السبب إشي تاني.
#define TX_WEAK_RSSI_DBM       (-75)

// سقف التأخير: فوق ثانية (٣٢ كيلو) منرمي الأقدم ومنكمّل من الجديد، وبنطبعه.
// صوت متأخّر تلات ثواني مش محادثة.
#define TX_MAX_LATENCY_BYTES   (32 * 1024)

// بايتات انرمت عشان نلحق الوقت الحقيقي.
static volatile uint32_t s_tx_stale_bytes;

// كم مرّة كان المقبس مشغول (تأخير، مش ضياع). صفر = السبب برّا اللوح.
static volatile uint32_t s_tx_lock_drops;

// The wake word while listening: he is done; the uplink task tells the server.
volatile bool s_listen_end_pending;

// Queue mic audio for the uplink; never blocks or touches the socket (a
// blocking write on a weak link made esp_websocket_client drop the whole call).
// When full, drop the NEWEST audio so what is queued stays in order.
bool mic_send(const void *pcm, size_t bytes) {
    if (!s_tx_stream || !s_authed) return false;
    size_t room = xStreamBufferSpacesAvailable(s_tx_stream);
    if (room < bytes) {
        s_tx_drop_bytes += bytes;
        return false;
    }
    return xStreamBufferSend(s_tx_stream, pcm, bytes, 0) == bytes;
}

// A socket write can take far past the watchdog's ten seconds on a link that drips: the poll
// waits TX_SEND_TIMEOUT_MS, the TLS write the socket's own timeout (ten seconds, partial writes
// retried), and a failed write then waits for the client's lock with no limit while its task
// reads. So the two sends are not watched; instead the time a send began is kept, and the
// session manager hangs up and calls again when one has hung past TX_STUCK_MS.
_Atomic int64_t s_tx_send_since;   // 0: no send in progress

static void tx_send_begin(void) {
    s_tx_send_since = now_ms();
    health_unwatch();
}

static void tx_send_end(void) {
    health_watch();
    health_feed();
    s_tx_send_since = 0;
}

// Drains the uplink buffer on its own task, so slow writes block nothing real-time.
void ws_tx_task(void *arg) {
    (void)arg;
    uint8_t *chunk = heap_caps_malloc(TX_CHUNK_BYTES, MALLOC_CAP_SPIRAM);
    if (!chunk) {
        ESP_LOGE(TAG, "uplink buffer alloc failed");
        status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
        vTaskDelete(NULL);
        return;
    }
    health_watch();
    for (;;) {
        health_feed();
        // Lock the socket BEFORE reading: audio read and then not sent is deleted mid-word.
        if (xSemaphoreTake(s_ws_mutex, pdMS_TO_TICKS(100)) != pdTRUE) {
            s_tx_lock_drops++;   // now a delay counter, not a loss counter
            continue;
        }
        // Ask the client (not s_authed) and ask before reading: the socket can be gone
        // before DISCONNECTED arrives, and pushing at it floods the log.
        const bool live = s_client && esp_websocket_client_is_connected(s_client);
        if (s_authed && !live) {
            // Hand it to the grace timer, which waits for the auto-reconnect.
            s_authed = false;
            if (s_session_active && !s_link_lost_ms) s_link_lost_ms = now_ms();
            ESP_LOGW(TAG, "socket gone without a disconnect event — "
                          "holding the session for the reconnect");
        }
        if (!(live && s_authed)) {
            xSemaphoreGive(s_ws_mutex);
            vTaskDelay(pdMS_TO_TICKS(20));
            continue;            // nothing read, so nothing lost
        }

        if (s_barge_pending) {
            // Ahead of the audio: the server stops her reply without waiting to be sure itself.
            s_barge_pending = false;
            static const char barge[] = "{\"type\":\"barge_in\"}";
            tx_send_begin();
            esp_websocket_client_send_text(s_client, barge, sizeof(barge) - 1,
                                           pdMS_TO_TICKS(TX_SEND_TIMEOUT_MS));
            tx_send_end();
        }
        if (s_listen_end_pending) {
            // The wake word while listening: he is done, and she asks what to keep.
            s_listen_end_pending = false;
            static const char done[] = "{\"type\":\"listen_end\",\"by\":\"wake\"}";
            tx_send_begin();
            esp_websocket_client_send_text(s_client, done, sizeof(done) - 1,
                                           pdMS_TO_TICKS(TX_SEND_TIMEOUT_MS));
            tx_send_end();
        }

        // Catch up to real time: drop the oldest past TX_MAX_LATENCY_BYTES, counted and logged.
        size_t stale = tx_stale(xStreamBufferBytesAvailable(s_tx_stream), s_tx_protected,
                                TX_MAX_LATENCY_BYTES);
        while (stale) {
            size_t drop = xStreamBufferReceive(s_tx_stream, chunk,
                                               stale < TX_CHUNK_BYTES ? stale : TX_CHUNK_BYTES, 0);
            if (drop == 0) break;
            s_tx_stale_bytes += drop;
            stale -= drop;
        }

        // Zero timeout inside the lock, so teardown never waits on a silent mic.
        size_t n = xStreamBufferReceive(s_tx_stream, chunk, TX_CHUNK_BYTES, 0);
        if (n) {
            const uint32_t held = s_tx_protected;
            s_tx_protected -= held < n ? held : (uint32_t)n;
            tx_send_begin();
            const int sent = esp_websocket_client_send_bin(s_client, (const char *)chunk, n,
                                                           pdMS_TO_TICKS(TX_SEND_TIMEOUT_MS));
            tx_send_end();
            if (sent < 0) {
                // Count failed writes.
                s_tx_drop_bytes += n;
                static int64_t s_last_fail_log;
                if (now_ms() - s_last_fail_log > 5000) {
                    s_last_fail_log = now_ms();
                    ESP_LOGW(TAG, "uplink write failed (%u bytes lost so far)",
                             (unsigned)s_tx_drop_bytes);
                }
            }
        }
        xSemaphoreGive(s_ws_mutex);
        if (n == 0) {
            s_tx_protected = 0;   // nothing queued: a count that ran late ends here
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }

        // A persistently deep buffer means the link can't keep up.
        size_t queued = xStreamBufferBytesAvailable(s_tx_stream);
        const int64_t t = now_ms();
        static int64_t s_backlog_since;   // when the queue first went deep
        static int64_t s_warned_at;       // when we last announced it

        if (queued > TX_BACKLOG_WARN_BYTES) {
            if (s_backlog_since == 0) s_backlog_since = t;
            const sandy_status_t link = status_part_get(SANDY_PART_LINK);
            const bool already = (link == SANDY_ST_NET_SLOW || link == SANDY_ST_LINK_STALL);
            if (t - s_backlog_since > TX_BACKLOG_WARN_MS && !already) {
                // Pick the fault by signal strength: "move closer" is wrong advice on a strong link.
                const int rssi = wifi_sandy_rssi();
                const bool weak = (rssi != 0 && rssi < TX_WEAK_RSSI_DBM);
                status_set(SANDY_PART_LINK, weak ? SANDY_ST_NET_SLOW : SANDY_ST_LINK_STALL);
                s_warned_at = t;
                // Log RSSI with the backlog: below ~-75 dBm the radio can't carry real-time audio.
                ESP_LOGW(TAG, "audio backing up: %u bytes queued, rssi=%d dBm "
                              "(%s), socket busy %lu times, %lu bytes dropped "
                              "as stale",
                         (unsigned)queued, rssi, weak ? "weak" : "fine",
                         (unsigned long)s_tx_lock_drops,
                         (unsigned long)s_tx_stale_bytes);
            }
        } else if (queued < TX_BACKLOG_CLEAR_BYTES) {
            s_backlog_since = 0;
            const sandy_status_t link = status_part_get(SANDY_PART_LINK);
            if (s_authed && t - s_warned_at > TX_BACKLOG_HOLD_MS &&
                (link == SANDY_ST_NET_SLOW || link == SANDY_ST_LINK_STALL)) {
                status_set(SANDY_PART_LINK, SANDY_ST_OK);
            }
        }
        // Between thresholds: leave the status alone (hysteresis).
    }
}

// Empties the uplink buffer from the reading side, under s_ws_mutex like ws_tx_task's reads:
// xStreamBufferReset is not safe while proc_task may be writing (mic_send), a read is.
void tx_stream_drain(void) {
    if (!s_tx_stream) return;
    uint8_t tmp[256];
    while (xStreamBufferReceive(s_tx_stream, tmp, sizeof(tmp), 0) > 0) {}
}

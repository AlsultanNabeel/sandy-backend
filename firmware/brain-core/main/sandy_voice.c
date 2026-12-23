// Real-time voice link: I2S mic/speaker <-> /voice WebSocket.
// Protocol (matches cloud/app/api/voice_ws/session.py):
//   1. WSS connect, send {"type":"hello","device_id":"...","ts":<unix_ms>,"hmac":"<hex>"[,"kv":2]}
//      hmac = HMAC-SHA256(key, device_id + str(ts)); key = own key ("kv":2) or shared SANDY_WS_HMAC_KEY.
//   2. Wait for {"type":"auth_ok"}.
//   3. Up: PCM 16-bit LE 16 kHz mono. Down: PCM 16-bit LE 24 kHz mono.
//      Control frames, read by "type": auth_ok, mood, end_turn, interrupted, working, ping,
//      and {"type":"error","msg":"<code>"} (on_server_error lists the codes).
//      Up control: {"type":"barge_in"} the moment someone talks over her (she is already silent here).
// Both mics and the speaker reference go through the esp-sr audio front end (echo cancelling,
// the two mics separated into one voice, voice detection, the wake word); only speech goes up.

#include "sandy_events.h"
#include "sandy_psram.h"
#include "sandy_clock.h"
#include "sandy_reach.h"
#include "sandy_voice.h"
#include "config.h"
#include "sandy_identity.h"
#include "sandy_types.h"

#include <ctype.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/stream_buffer.h"
#include "freertos/semphr.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "esp_websocket_client.h"
#include "sandy_ws_tls.h"
#include "esp_crt_bundle.h"
#include "esp_netif.h"
#include "driver/i2s_std.h"
#include "mbedtls/md.h"
#include "mbedtls/platform_util.h"   // zeroize key bytes
#include "nvs.h"
#include "esp_heap_caps.h"

#include "esp_afe_sr_iface.h"
#include "esp_afe_sr_models.h"
#include "esp_afe_config.h"
#include "esp_wn_iface.h"
#include "model_path.h"

#include "sandy_wifi.h"
#include "sandy_status.h"
#include "sandy_audio_ctl.h"
#include "sandy_net_busy.h"
#include "sandy_health.h"
#include "sandy_echo_probe.h"
#include "sandy_clips.h"
#include "sandy_say_rules.h"
#include "sandy_rx_rules.h"
#include <math.h>   // sqrt for the per-mic level meters
#if ENABLE_BUZZER
#include "sandy_buzzer.h"
#endif
#if ENABLE_FACE
#include "sandy_face.h"
#endif
#if ENABLE_SERVO
#include "sandy_servo.h"
#endif

// Local face states: listening while open, idle after. While she speaks, the face the
// server reads from her words (a `mood` frame; happy until one comes), and after the
// reply the one `end_turn` names, held AFTER_FACE_MS before listening again.
#define AFTER_FACE_MS 2500
#if ENABLE_FACE
#define VOICE_FACE(mood) face_set_mood(mood)
// الحارس بالوش بيرجّع التعبير العابر اللي طوّل أكتر من الجلسة.
#define VOICE_SESSION(on) face_set_session_active(on)
#else
#define VOICE_FACE(mood) do {} while (0)
#define VOICE_SESSION(on) do {} while (0)
#endif

#if ENABLE_LED
#include "sandy_led.h"
#define VOICE_LED(st) led_set_state(st)
#else
#define VOICE_LED(st) do {} while (0)
#endif

static const char *TAG = "voice";

static esp_websocket_client_handle_t s_client;
static SemaphoreHandle_t s_ws_mutex;  // guards s_client create/send/destroy
static i2s_chan_handle_t s_rx_chan;   // INMP441 mic
static i2s_chan_handle_t s_tx_chan;   // MAX98357 amp
static StreamBufferHandle_t s_spk_stream;   // server audio waiting to play
static StreamBufferHandle_t s_tx_stream;    // mic audio waiting to go up
static volatile uint32_t s_tx_drop_bytes;   // uplink too far behind
static volatile bool s_authed;
// Timestamps shared across tasks and cores are _Atomic: a plain 64-bit read on this 32-bit
// core is two loads, and one torn by the other core's write is off by about 50 days.
static _Atomic int64_t s_last_rx_audio_ms;  // last time we got Sandy's audio
static volatile bool s_playing;              // true only while actively playing audio
static volatile int  s_out_level;            // 0..100, what the amp plays now (lip sync)

// Playback counters since boot: dropped > 0 = jitter overflow, gaps = mid-reply dropouts.
static volatile uint32_t s_spk_rx_bytes;     // audio received from the cloud
static volatile uint32_t s_spk_drop_bytes;   // received but didn't fit the buffer
static uint32_t s_spk_play_bytes;            // actually written to the amp
static int s_spk_gaps;                       // playback restarts within 2s
// This call's playback, for the event that ends it (call_play_report): the counters as the
// call opened, the largest cushion it reached, and the longest wait between two pieces of
// her audio inside one reply (the socket task's; 0 until a reply's second piece).
static int      s_call_gaps0;
static uint32_t s_call_drop0;
static size_t   s_call_cushion_max;
static volatile int32_t s_call_wait_max_ms;
static int64_t  s_rx_piece_ms;               // the socket task's: when the last piece came

// Barge-in: the buffer is dumped.
static volatile bool s_spk_flush;
// What the server's frames leave behind: her open reply, the mute after a barge-in, a cut
// frame's half sample, the call's mode (sandy_rx_rules.h).
static rx_state_t s_rx;
// Her face for this reply, and the one to hold once it has played (MOOD_COUNT: none).
static volatile sandy_mood_t s_talk_mood = MOOD_HAPPY;
static volatile sandy_mood_t s_after_mood = MOOD_COUNT;
static _Atomic int64_t s_after_until_ms;   // 0: not holding an after-reply face
// Safety cap only: a server that never answers the barge-in does not mute her for good.
#define SPK_SQUELCH_MAX_MS  5000

// The audio front end: spk_task keeps a 16 kHz copy of what the amp plays (the
// reference, s_ref_ring); mic_task feeds it with both mics; proc_task reads one clean voice back.
static const esp_afe_sr_iface_t *s_afe;
static esp_afe_sr_data_t *s_afe_data;
static int s_afe_feed_chunk;                  // samples per channel per feed()
static srmodel_list_t *s_models;              // esp-sr models from the "model" partition
static bool s_wake_ready;                     // a wake word model is running
// Someone talked over her: the uplink task tells the server before the next audio.
static volatile bool s_barge_pending;
#if ENABLE_SERVO
// Per-mic first-difference energy (~400 ms smoothing): which side the caller is on.
static volatile int s_ear_l, s_ear_r;
#endif

// When the WS dropped mid-session (0 = up). Outside the wake-word guard: always written.
static _Atomic int64_t s_link_lost_ms;

// Server refused this device (key or clock). Holds wake words off until the back-off
// passes, instead of retrying every five seconds; the next call clears it. A refused key
// waits 10 min; `rekey_needed` only a minute, since the owner re-keying in the app opens a
// 15 min window the next wake word must land in.
static volatile bool    s_auth_refused;
static _Atomic int64_t s_auth_refused_at;
static volatile int32_t s_refused_backoff_ms;
#define VOICE_AUTH_BACKOFF_MS  (10 * 60 * 1000)
#define VOICE_REKEY_BACKOFF_MS (60 * 1000)

// Preroll bytes the uplink must not trim as stale (the question said with the wake word).
static volatile uint32_t s_tx_protected;

// Send the preroll as soon as auth_ok arrives, not on the next loud frame.
static volatile bool s_preroll_due;

// Two writers (websocket, local sounds); a stream buffer allows one at a time.
static SemaphoreHandle_t s_spk_wr_lock;

// The WS (paid link) is up only between a wake word and the following silence.
static volatile bool s_session_active;       // WS up + mic streaming
static volatile bool s_wake_req;             // wake heard; manager should open
static _Atomic int64_t s_wake_tone_until;   // the "heard you" tone plays until then
#if ENABLE_SERVO
// The tone, the radio's TLS handshake and the neck at once froze the board on the wake word
// (14 Dec 2026): the neck turns last, once the call is open (neck_turn_tick).
static _Atomic int s_turn_to = -1;           // angle toward the caller, or -1
static _Atomic int64_t s_turn_by;            // turn by then even with no call
#endif
static _Atomic int64_t s_session_voice_ms;  // last user/Sandy activity while open
static int64_t s_session_open_ms;            // when this session opened


// Pre-roll: audio between wake word and auth_ok (~1.2 s handshake), sent first.
// When full, the OLDEST audio is kept (the question).
static StreamBufferHandle_t s_preroll;
#define PREROLL_BYTES   (128 * 1024)  // 4 s at 16 kHz / 16-bit

// ~100 ms frames at 16 kHz.
#define MIC_FRAME_SAMPLES   1600
// A mic failing this long gets its channel restarted; this many restarts in a row is a fault.
#define MIC_RESTART_AFTER_MS       2000
#define MIC_RESTARTS_BEFORE_FAULT  3
// The amp takes 40 ms chunks into ~60 ms of DMA: a write this late means it is wedged.
#define SPK_WRITE_TIMEOUT_MS       500
#define SPK_FAILS_BEFORE_RESTART   3
// Only the mic's or the amp's own fault is cleared by their recovery.
static volatile bool s_mic_fault, s_spk_fault;

// Below this largest internal block, a failed open is out-of-memory, not network.
// Measured: sessions open fine at 6144 (TLS uses PSRAM); the "before open" log prints it.
#define WS_TASK_MIN_BLOCK   4096

// 128 KB PSRAM ≈ 4 s of uplink audio before drops (link stalls ~1 s here).
#define TX_STREAM_BYTES        (128 * 1024)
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
#define SPK_CHUNK_BYTES     1920    // ~40 ms at 24 kHz / 16-bit
// Adaptive jitter buffer: starts short, grows a step on every audible gap, shrinks
// after a run of clean replies. 24 kHz 16-bit = 48000 B/s: 120 ms min, 480 ms max, 90 ms steps.
#define SPK_PREBUF_MIN      5760
#define SPK_PREBUF_MAX      23040
#define SPK_PREBUF_STEP     4320
// النزول أبطأ من الطلوع بقصد: التقطيع أسوأ من التأخير.
#define SPK_CALM_REPLIES    4

// The first call starts at 300 ms (on this Wi-Fi the first reply grew it there anyway).
static size_t s_prebuf = SPK_PREBUF_MIN + 2 * SPK_PREBUF_STEP;
// Her audio played in this call, in ms: the echo cancelling has learned the room only after
// a few seconds of it, so no voice stops her before VOICE_BARGE_AFTER_MS.
static volatile int32_t s_played_ms;
static int    s_calm_replies;
// 3>>3 = 0.375 of full scale.
#define SPK_VOL_MUL         3
#define SPK_VOL_SHIFT       3

// Wall clock: only for the HMAC timestamp.
static int64_t wall_ms(void) {
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (int64_t)tv.tv_sec * 1000 + tv.tv_usec / 1000;
}

// Durations use the monotonic clock: SNTP steps the wall clock.
static int64_t now_ms(void) {
    return esp_timer_get_time() / 1000;
}

static int64_t max_ms(int64_t a, int64_t b) {
    return a > b ? a : b;
}

// The hello must fall inside the server's 30 s replay window, so no session opens until
// the clock is set (sandy_clock.c, started by app_main once there is a network).
#define CLOCK_UNSET_SHOW_MS  60000   // after this long unset, she says so
static volatile bool s_not_paired;   // the server opens no call: no account paired this board
// The server ended or refused this call for a reason of its own (its fault, the day's minutes,
// another call, its time limit): hang up now, with no back-off; the next wake word asks again.
static volatile bool s_server_ended;
// What she does once that call is down: a tone and a face (MELODY_NONE / MOOD_COUNT: nothing).
static volatile sandy_melody_t s_end_melody = MELODY_NONE;
static volatile sandy_mood_t s_end_mood = MOOD_COUNT;
static volatile bool s_server_closed; // the server closed the socket cleanly: the call is over
// The server repeats {"type":"working"} while a tool runs (a search, a picture): each one keeps
// the call open, up to VOICE_WORKING_MAX_MS from the first, so a slow tool's answer is heard.
static _Atomic int64_t s_working_since;   // 0: no tool running
static _Atomic int64_t s_last_rx_any_ms;  // any frame from the server (its ping every 20 s)
// The wake word while listening: he is done; the uplink task tells the server.
static volatile bool s_listen_end_pending;
// This call got an auth_ok: a drop after it is the link, before it the server was never reached.
static volatile bool s_call_authed;
// Set by each auth_ok of a call, taken by the next disconnect: one link_dropped event per
// drop, not one per failed reconnect after it, and not lost when the uplink saw the socket
// gone first (ws_tx_task clears s_authed before the event comes).
static _Atomic bool s_drop_due;

#if SANDY_RADIO
// ── The radio (phase six, ARCHITECTURE_MAP §2.4f) ──
// Its own socket, "mode":"radio" in the hello, never open beside a call (one TLS session,
// sandy_net_busy.h): the wake word ducks it and closes it, the call runs as always, and when the
// call ends it opens again if still wanted. The server decodes the station and sends the call's
// own PCM, which plays from its own buffer under her voice.
typedef enum { RADIO_END_NONE = 0, RADIO_END_STOP, RADIO_END_SLEEP, RADIO_END_RESTART } radio_end_t;
static StreamBufferHandle_t s_radio_stream;   // the station, waiting to play (PSRAM)
static int16_t *s_radio_mix;                  // spk_task's: one chunk of it (PSRAM)
static volatile bool s_radio_want;            // asked for: the server's "open", or the call's frame
static volatile bool s_radio_active;          // the socket open now is the radio's
static volatile bool s_radio_dropped;         // that socket closed with no radio_end
static volatile int  s_radio_gain = 50;       // 0..100, the server's {"type":"radio","gain":N}
static volatile radio_end_t s_radio_end;      // its radio_end, for the session manager
static volatile bool s_radio_fading;          // a sleep timer's end: fade out, then drop it
static volatile bool s_radio_flush;           // drop what is buffered (stopped)
static uint8_t s_radio_carry;                 // a half sample split across two frames
static volatile bool s_radio_has_carry;
static volatile uint32_t s_radio_drop_bytes;  // came, and did not fit the buffer
static int64_t s_radio_open_ms;               // when this socket opened
static _Atomic int64_t s_radio_since_ms;      // asked for, or last talked to (RADIO_MAX_MS)
static int64_t s_radio_retry_at;              // a dropped socket opens again at this time
static int     s_radio_tries;                 // drops in a row: 3, 10, 30 s, then it stops
static bool s_call_over_radio;               // this call opened while the radio was wanted
// The wake word counts over the radio from this moment (RADIO_WAKE_AFTER_MS): INT64_MAX while
// its socket connects, auth_ok + the hold once it is up, 0 with no radio socket.
static _Atomic int64_t s_radio_wake_from_ms;
// A wake word over the playing radio, waiting for his words (RADIO_WAKE_CONFIRM_MS): when it
// came, else 0. The radio is silent meanwhile, its socket still open.
static _Atomic int64_t s_radio_confirm_at;
#define RADIO_SOCKET() (s_radio_active)
// How long a quiet call stays open: shorter or longer over the radio (RADIO_CALL_IDLE_MS).
#define CALL_IDLE_MS() (s_call_over_radio ? RADIO_CALL_IDLE_MS : VOICE_SESSION_IDLE_MS)
#else
#define RADIO_SOCKET() (false)
#define CALL_IDLE_MS() (VOICE_SESSION_IDLE_MS)
#endif
// ── This board's own voice key ──
// Right after pairing, the server answers a shared-key hello with "device_key";
// it is saved and signs later hellos ("kv":2), after which the shared key is
// refused for this board. "key_unknown" drops it and the board re-enrols.
// Loaded at boot (voice_key_init), safe mode too: a signed erase or Wi-Fi command is checked
// with it. The call's socket and the control link (sandy_link.c) both sign with it and may
// both be handed it, so every touch is under s_key_lock.
#define DEVKEY_NS  "sandy_vkey"
#define DEVKEY_HEX 64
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

// The call's hello, or the radio's.
static int build_hello(char *out, size_t out_len) {
    return voice_hello(out, out_len, RADIO_SOCKET() ? ",\"caps\":[\"listen\"],\"mode\":\"radio\""
                                                    : ",\"caps\":[\"listen\"]");
}

// Mic DMA buffers the reader was too late for (the driver overwrote them): each one is 10 ms
// heard by nobody, and a slip in the echo reference's pairing until ref_measure moves it.
static volatile uint32_t s_mic_overruns;

static bool IRAM_ATTR on_mic_overrun(i2s_chan_handle_t h, i2s_event_data_t *e, void *ctx) {
    (void)h; (void)e; (void)ctx;
    s_mic_overruns++;
    return false;   // woke no task
}

// Checked, not asserted: a mis-wired mic must disable voice, not abort the board.
#define I2S_TRY(what, call)                                                    \
    do {                                                                       \
        err = (call);                                                          \
        if (err != ESP_OK) {                                                   \
            ESP_LOGE(TAG, "i2s %s: %s", (what), esp_err_to_name(err));         \
            goto fail;                                                         \
        }                                                                      \
    } while (0)

static esp_err_t i2s_start(void) {
    esp_err_t err;

    // Mic: two INMP441 on I2S_NUM_0, RX, 32-bit STEREO (one per slot), mixed to mono.
    // Mono mode read the empty slot.
    i2s_chan_config_t rx_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    // 10 ms buffers, ten to a read: a read returns as its last sample is heard, which is
    // what the echo reference is timed against (ref_measure: a reading wobbles by one buffer,
    // so its 240-sample bar needs them at 160). Eight of them: 80 ms of slack.
    rx_cfg.dma_frame_num = VOICE_IN_RATE / 100;
    rx_cfg.dma_desc_num = 8;
    I2S_TRY("mic channel", i2s_new_channel(&rx_cfg, NULL, &s_rx_chan));
    i2s_std_config_t rx_std = {
        .clk_cfg  = I2S_STD_CLK_DEFAULT_CONFIG(VOICE_IN_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT,
                                                        I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = PIN_I2S_MIC_SCK,
            .ws   = PIN_I2S_MIC_WS,
            .dout = I2S_GPIO_UNUSED,
            .din  = PIN_I2S_MIC_SD,
            .invert_flags = {0},
        },
    };
    I2S_TRY("mic std mode", i2s_channel_init_std_mode(s_rx_chan, &rx_std));
    const i2s_event_callbacks_t rx_cbs = { .on_recv_q_ovf = on_mic_overrun };
    I2S_TRY("mic overrun count", i2s_channel_register_event_callback(s_rx_chan, &rx_cbs, NULL));
    I2S_TRY("mic enable", i2s_channel_enable(s_rx_chan));

    // Speaker: MAX98357 on I2S_NUM_1, TX, 16-bit 24 kHz.
    i2s_chan_config_t tx_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_MASTER);
    // Underrun plays silence, not a repeat of the last DMA block.
    tx_cfg.auto_clear_after_cb = true;
    // ~60 ms DMA, kept small: the AEC reference is aligned to this depth. Jitter is PSRAM's job.
    tx_cfg.dma_frame_num = 240;
    I2S_TRY("amp channel", i2s_new_channel(&tx_cfg, &s_tx_chan, NULL));
    i2s_std_config_t tx_std = {
        .clk_cfg  = I2S_STD_CLK_DEFAULT_CONFIG(VOICE_OUT_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT,
                                                        I2S_SLOT_MODE_MONO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = PIN_I2S_SPK_BCLK,
            .ws   = PIN_I2S_SPK_LRC,
            .dout = PIN_I2S_SPK_DIN,
            .din  = I2S_GPIO_UNUSED,
            .invert_flags = {0},
        },
    };
    I2S_TRY("amp std mode", i2s_channel_init_std_mode(s_tx_chan, &tx_std));
    // Preload silence so the first DMA cycle isn't stale buffer contents.
    {
        static const uint8_t zeros[1440] = {0};
        size_t loaded = 0, w = 0;
        for (int i = 0; i < 8 && i2s_channel_preload_data(s_tx_chan, zeros, sizeof(zeros), &w) == ESP_OK && w > 0; i++) {
            loaded += w;
        }
        (void)loaded;
    }
    I2S_TRY("amp enable", i2s_channel_enable(s_tx_chan));
    return ESP_OK;

fail:
    // Release both channels so a retry isn't blocked; disable() may warn, harmless.
    if (s_tx_chan) {
        i2s_channel_disable(s_tx_chan);
        i2s_del_channel(s_tx_chan);
        s_tx_chan = NULL;
    }
    if (s_rx_chan) {
        i2s_channel_disable(s_rx_chan);
        i2s_del_channel(s_rx_chan);
        s_rx_chan = NULL;
    }
    return err;
}
#undef I2S_TRY

// A control message, assembled from its pieces before it is read: the server may split
// it into frames (continuations) or the client into events. PSRAM, from voice_task.
#define RX_TEXT_MAX 2048
static char *s_rx_text;
static int   s_rx_text_len;
static bool  s_rx_text_over;     // longer than RX_TEXT_MAX: dropped whole
static uint8_t s_rx_op;          // 0x1 text or 0x2 audio: what a continuation continues

// قيمة نصّية من إطار تحكّم، بالإيد بلا محلّل JSON.
// بتقرا الإطار كله: مفتاح الوسيط بيجي بآخر المصافحة.
static bool json_str_field(const char *data, int len, const char *key,
                           char *out, size_t cap) {
    if (!data || len <= 0 || cap == 0) return false;
    out[0] = '\0';

    // منقبل `"key":"x"` و`"key": "x"` (الخادم بيحط فراغ).
    char pat[24];
    int pn = snprintf(pat, sizeof(pat), "\"%s\":", key);
    if (pn <= 0 || pn >= (int)sizeof(pat)) return false;

    // الإطار مش منتهي بصفر بالضرورة.
    const char *end = data + len;
    const char *p = NULL;
    for (int i = 0; i + pn <= len; i++) {
        if (!memcmp(data + i, pat, pn)) { p = data + i + pn; break; }
    }
    if (!p) return false;

    while (p < end && (*p == ' ' || *p == '\t' || *p == '\n' || *p == '\r')) p++;
    if (p >= end || *p != '"') return false;   // مش قيمة نصّية
    p++;

    size_t j = 0;
    while (p < end && *p != '"' && j + 1 < cap) {
        if (*p == '\\' && p + 1 < end) p++;   // \" و \\ بيمرّوا كما هنّ
        out[j++] = *p++;
    }
    // اقتباس ناقص = إطار مقصوص؛ ما منحفظ نص قيمة.
    if (p >= end || *p != '"') return false;
    out[j] = '\0';
    return j > 0;
}

#if SANDY_RADIO
// Where a control frame's `"key":` value starts (spaces skipped), or NULL.
static const char *json_value(const char *data, int len, const char *key) {
    char pat[24];
    int pn = snprintf(pat, sizeof(pat), "\"%s\":", key);
    if (!data || len <= 0 || pn <= 0 || pn >= (int)sizeof(pat)) return NULL;
    for (int i = 0; i + pn <= len; i++) {
        if (!memcmp(data + i, pat, pn)) {
            const char *p = data + i + pn;
            while (p < data + len && (*p == ' ' || *p == '\t')) p++;
            return p < data + len ? p : NULL;
        }
    }
    return NULL;
}

// A whole number from 0 to 999 (the radio's gain).
static bool json_small_int(const char *data, int len, const char *key, int *out) {
    const char *p = json_value(data, len, key);
    if (!p || *p < '0' || *p > '9') return false;
    int v = 0;
    for (int d = 0; p < data + len && *p >= '0' && *p <= '9' && d < 3; p++, d++) v = v * 10 + (*p - '0');
    *out = v;
    return true;
}

// true or false.
static bool json_bool(const char *data, int len, const char *key, bool *out) {
    const char *p = json_value(data, len, key);
    if (!p) return false;
    const int left = (int)(data + len - p);
    if (left >= 4 && !memcmp(p, "true", 4)) { *out = true; return true; }
    if (left >= 5 && !memcmp(p, "false", 5)) { *out = false; return true; }
    return false;
}

// {"type":"radio",…}: its gain on the radio's socket, "want" on a call's (her reply to "play
// the radio on the robot", or "stop it").
static void on_radio_frame(const char *msg, int len) {
    int gain;
    bool want;
    if (json_small_int(msg, len, "gain", &gain)) {
        s_radio_gain = gain > 100 ? 100 : gain;
        ESP_LOGI(TAG, "radio gain %d", s_radio_gain);
    }
    if (json_bool(msg, len, "want", &want)) {
        s_radio_want = want;
        if (want) {
            s_radio_since_ms = now_ms();
            s_radio_tries = 0;
            s_radio_retry_at = 0;
        } else {
            s_radio_flush = true;
        }
        ESP_LOGI(TAG, "radio %s after this call", want ? "wanted" : "not wanted");
    }
}

// {"type":"radio_end","why":…}: the server closes the radio; the session manager acts on it.
static void on_radio_end(const char *msg, int len) {
    char why[16];
    if (!json_str_field(msg, len, "why", why, sizeof(why))) why[0] = '\0';
    s_radio_end = !strcmp(why, "restart") ? RADIO_END_RESTART
                : !strcmp(why, "sleep")   ? RADIO_END_SLEEP : RADIO_END_STOP;
    ESP_LOGI(TAG, "the server ended the radio (%s)", why[0] ? why : "no reason");
}

// The station's PCM, into its own buffer: its half samples paired like hers (on_ws_event).
static void radio_rx(const uint8_t *p, size_t len) {
    if (!s_radio_stream || len == 0) return;
    if (s_radio_has_carry) {
        uint8_t pair[2] = { s_radio_carry, p[0] };
        s_radio_has_carry = false;
        if (xStreamBufferSend(s_radio_stream, pair, 2, 0) != 2) s_radio_drop_bytes += 2;
        p++;
        len--;
    }
    if (len & 1) {
        s_radio_carry = p[len - 1];
        s_radio_has_carry = true;
        len--;
    }
    size_t space = xStreamBufferSpacesAvailable(s_radio_stream) & ~(size_t)1;
    size_t n = len < space ? len : space;
    if (n) xStreamBufferSend(s_radio_stream, p, n, 0);
    if (n < len) s_radio_drop_bytes += (uint32_t)(len - n);
}
#endif

// The mood a server frame names, when the face can show it.
static bool frame_mood(const char *msg, int len, sandy_mood_t *out) {
#if ENABLE_FACE
    char name[16];
    return json_str_field(msg, len, "mood", name, sizeof(name)) && face_mood_by_name(name, out);
#else
    (void)msg; (void)len; (void)out;
    return false;
#endif
}

// The server ends the call for a reason of its own: say it with a status, and once the call is
// down, a tone and a face (the session manager plays them after session_end's idle face).
static void server_ended(sandy_part_t part, sandy_status_t st, sandy_melody_t melody,
                         sandy_mood_t mood) {
    if (st != SANDY_ST_OK) status_set(part, st);
    s_end_melody = melody;
    s_end_mood = mood;
    s_server_ended = true;
}

// Refused for a fault only the owner can fix: no new call until `backoff_ms` passes, and a
// wake word meanwhile shows this status again instead of reconnecting.
static volatile sandy_part_t   s_refused_part = SANDY_PART_LINK;
static volatile sandy_status_t s_refused_status = SANDY_ST_AUTH_FAILED;
static void server_refused(sandy_part_t part, sandy_status_t st, int32_t backoff_ms) {
    s_refused_backoff_ms = backoff_ms;
    s_refused_part = part;
    s_refused_status = st;
    status_set(part, st);
    s_end_melody = MELODY_ERROR;
    s_end_mood = MOOD_CONFUSED;
    s_auth_refused_at = now_ms();
    s_auth_refused = true;
}

// {"type":"error","msg":"<code>"}: each code the server sends, and what she does about it.
static void on_server_error(const char *code) {
    if (!strcmp(code, "key_unknown")) {
        // Key revoked or unknown: re-enrol with the shared key next session.
        voice_key_store(NULL);
    } else if (!strcmp(code, "not_paired")) {
        // No account owns this board yet: the call ends here and she answers locally.
        s_end_melody = MELODY_ERROR;
        s_end_mood = MOOD_CONFUSED;
        s_not_paired = true;
        status_set(SANDY_PART_IDENTITY, SANDY_ST_NOT_PAIRED);
        ESP_LOGW(TAG, "server opens no call: this board is not paired — pair it in the app");
    } else if (!strcmp(code, "replay")) {
        // Our time is off, not our key: resync and try again, no ten-minute lockout.
        clock_refuse();
        status_set(SANDY_PART_CLOCK, SANDY_ST_NO_CLOCK);
        ESP_LOGE(TAG, "server says our clock is off — resyncing before the next session");
    } else if (!strcmp(code, "auth_fail") || !strcmp(code, "auth_not_configured") ||
               !strcmp(code, "bad_handshake")) {
        // Config problem (the key): show it instead of reconnecting forever.
        server_refused(SANDY_PART_LINK, SANDY_ST_AUTH_FAILED, VOICE_AUTH_BACKOFF_MS);
        ESP_LOGE(TAG, "server refused this device (%s) — check the key "
                      "(no new session for %d min)", code, VOICE_AUTH_BACKOFF_MS / 60000);
    } else if (!strcmp(code, "rekey_needed")) {
        // The server wants this board's key issued again: only the owner, from the app, can.
        server_refused(SANDY_PART_IDENTITY, SANDY_ST_REKEY, VOICE_REKEY_BACKOFF_MS);
        ESP_LOGE(TAG, "server wants this robot re-secured from the app "
                      "(no new session for %d s)", VOICE_REKEY_BACKOFF_MS / 1000);
    } else if (!strcmp(code, "call_minutes_exceeded")) {
        server_ended(SANDY_PART_LINK, SANDY_ST_NO_MINUTES, MELODY_SAD, MOOD_DISAPPOINTED);
        ESP_LOGW(TAG, "the day's call minutes are spent");
    } else if (!strcmp(code, "call_busy")) {
        server_ended(SANDY_PART_LINK, SANDY_ST_CALL_BUSY, MELODY_NO, MOOD_WORRIED);
        ESP_LOGW(TAG, "another call is already open on this account");
    } else if (!strcmp(code, "server_error") || !strcmp(code, "live_error") ||
               !strcmp(code, "live_model_unavailable")) {
        // The server's side (a database read, the speech model): not ours, so no lockout and
        // the key is kept; the call ends now, not after fifteen seconds of nobody.
        server_ended(SANDY_PART_LINK, SANDY_ST_SERVER_BUSY, MELODY_ERROR, MOOD_WORRIED);
        ESP_LOGW(TAG, "the server could not hold the call (%s) — the next wake word tries again",
                 code);
    } else if (!strcmp(code, "server_busy") || !strcmp(code, "live_quota") ||
               !strcmp(code, "live_timeout")) {
        // Busy, not broken: a short "later" tone. No redial: the next wake word asks again.
        server_ended(SANDY_PART_LINK, SANDY_ST_SERVER_BUSY, MELODY_NO, MOOD_WORRIED);
        ESP_LOGW(TAG, "the server is busy (%s) — try again later", code);
    } else if (!strcmp(code, "call_replaced")) {
        // Another session of this board took the call over: this one just goes, quietly.
        server_ended(SANDY_PART_LINK, SANDY_ST_OK, MELODY_NONE, MOOD_COUNT);
        ESP_LOGI(TAG, "a newer session of this board took the call over");
    } else if (!strcmp(code, "call_time_limit")) {
        server_ended(SANDY_PART_LINK, SANDY_ST_OK, MELODY_BYE, MOOD_SLEEPY);
        ESP_LOGI(TAG, "the call reached the server's time limit");
    } else if (!strcmp(code, "call_idle")) {
        server_ended(SANDY_PART_LINK, SANDY_ST_OK, MELODY_NONE, MOOD_COUNT);
        ESP_LOGI(TAG, "the server ended the quiet call");
    } else if (!strcmp(code, "listen_idle")) {
        // Ten minutes of nobody while listening: the server kept the note and hung up.
        server_ended(SANDY_PART_LINK, SANDY_ST_OK, MELODY_NONE, MOOD_COUNT);
        ESP_LOGI(TAG, "listening ended after the quiet — the note is kept");
    } else {
        ESP_LOGW(TAG, "server error frame: %s", code[0] ? code : "(no code)");
    }
}

// One whole control message from the server, read by its "type".
static void on_ws_text(const char *msg, int len) {
    char type[24];
    if (!json_str_field(msg, len, "type", type, sizeof(type))) {
        ESP_LOGW(TAG, "control message with no type (%d bytes) ignored", len);
        return;
    }
    s_last_rx_any_ms = now_ms();
    if (!strcmp(type, "auth_ok")) {
        reach_mark();   // the server answered through this network
        s_authed = true;
        s_auth_refused = false;
        status_set(SANDY_PART_LINK, SANDY_ST_OK);   // clears the link's past failure
        status_set(SANDY_PART_IDENTITY, SANDY_ST_OK);   // paired since the last "not_paired"
        if (RADIO_SOCKET()) {
            ESP_LOGI(TAG, "auth ok, the radio plays");   // nobody is listened to: no face, no mic
#if SANDY_RADIO
            s_radio_wake_from_ms = now_ms() + RADIO_WAKE_AFTER_MS;
#endif
        } else {
            s_call_authed = true;
            s_drop_due = true;
            s_preroll_due = true;       // the words said while we were connecting
            s_link_lost_ms = 0;         // back on the air, drop the grace timer
            VOICE_FACE(MOOD_FOCUSED);   // she's listening now
            VOICE_LED(LED_STATE_LISTENING);
            ESP_LOGI(TAG, "auth ok, streaming");
            if (rx_new_socket(&s_rx)) {
                // The link dropped while she listened: the server kept the note and ended the
                // listening with the old socket, and this one is a talk call, which would answer
                // the people in the room. It ends here, and she shows why.
                server_ended(SANDY_PART_LINK, SANDY_ST_LINK_DROPPED, MELODY_ERROR, MOOD_WORRIED);
                ESP_LOGW(TAG, "the link dropped while listening: the note is kept, the call ends");
            }
        }

        char dk[DEVKEY_HEX + 8];
        if (json_str_field(msg, len, "device_key", dk, sizeof(dk))) voice_key_store(dk);
        // Copied where it is kept: no secret left on this task's stack (crash dumps).
        mbedtls_platform_zeroize(dk, sizeof(dk));
    } else if (!strcmp(type, "interrupted")) {
        // Server confirmed barge-in: drop stale audio.
        rx_interrupted(&s_rx);
        s_spk_flush = true;
        s_talk_mood = MOOD_HAPPY;   // the reply that set it is gone
        s_after_mood = MOOD_COUNT;
        ESP_LOGI(TAG, "interrupted by user (server)");
    } else if (!strcmp(type, "end_turn")) {
        rx_end_turn(&s_rx);   // stale turn fully drained server-side
        // It usually comes long before her audio ends, so the face waits for playback to
        // finish; when nothing is left to play, it shows now.
        sandy_mood_t mood = MOOD_HAPPY;
        if (frame_mood(msg, len, &mood)) {
            if (!s_playing && xStreamBufferIsEmpty(s_spk_stream)) {
                VOICE_FACE(mood);
                s_after_until_ms = now_ms() + AFTER_FACE_MS;
            } else {
                s_after_mood = mood;
            }
        }
        ESP_LOGD(TAG, "end of Sandy's turn");
    } else if (!strcmp(type, "mood")) {
        // What she is saying now: talk with that face (end_turn carries its own, above).
        sandy_mood_t mood = MOOD_HAPPY;
        if (frame_mood(msg, len, &mood)) {
            s_talk_mood = mood;
            if (s_playing) VOICE_FACE(mood);
        }
    } else if (!strcmp(type, "working")) {
        // A tool is running: her thinking face while she is not speaking (in listening mode
        // her face stays the listening one).
        if (!s_playing && xStreamBufferIsEmpty(s_spk_stream) && s_rx.mode != CALL_LISTEN) {
            VOICE_FACE(MOOD_THINKING);
        }
        // Always-on build: no idle close to hold off.
        const int64_t t = now_ms();
        if (!s_working_since) s_working_since = t;
        if (t - s_working_since < VOICE_WORKING_MAX_MS) s_session_voice_ms = t;
    } else if (!strcmp(type, "mode")) {
        char mode[12];
        if (!json_str_field(msg, len, "mode", mode, sizeof(mode))) mode[0] = '\0';
        const int64_t t = now_ms();
        if (!strcmp(mode, "listen") && s_rx.mode != CALL_LISTEN) {
            s_rx.mode = CALL_LISTEN;
            s_rx.listen_since = t;
            VOICE_FACE(MOOD_LISTENING);
            VOICE_LED(LED_STATE_LISTENING);   // white: what is said leaves the device
            ESP_LOGI(TAG, "listening mode: silent, writing it down");
        } else if (!strcmp(mode, "talk") && s_rx.mode == CALL_LISTEN) {
            s_rx.mode = CALL_TALK;
            // Her caps count the talk only: the cap moves on by the time listened, and the
            // quiet and no-reply clocks start now, or the call would end the moment she talks.
            s_session_open_ms += t - s_rx.listen_since;
            s_session_voice_ms = t;
            s_last_rx_audio_ms = t - VOICE_HALF_DUPLEX_TAIL_MS;
            VOICE_FACE(MOOD_FOCUSED);
            ESP_LOGI(TAG, "listening mode over after %lld s", (long long)((t - s_rx.listen_since) / 1000));
        }
    } else if (!strcmp(type, "listen_cue")) {
        // Ten quiet minutes: a soft tone, then the server keeps the note and hangs up.
#if ENABLE_BUZZER
        buzzer_play(MELODY_NOTIFY);
#endif
#if SANDY_RADIO
    } else if (!strcmp(type, "radio")) {
        on_radio_frame(msg, len);
    } else if (!strcmp(type, "radio_end")) {
        on_radio_end(msg, len);
#endif
    } else if (!strcmp(type, "error")) {
        char code[40];
        if (!json_str_field(msg, len, "msg", code, sizeof(code))) code[0] = '\0';
        on_server_error(code);
    } else if (strcmp(type, "ping") != 0) {   // ping: the server's keepalive, nothing to do
        ESP_LOGD(TAG, "control message of type %s ignored", type);
    }
}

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

static void ws_err_take(char *out, size_t cap) {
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

// The echo reference: every sample handed to the amp, silence included, in order, at 16 kHz.
// The amp never stops (spk_task writes silence when there is nothing to say), so a sample's
// place in this ring is its place on the amp's clock; the mic side pairs each mic sample with
// the reference sample played at the same moment (ref_pair_*), never with "whatever is queued".
#define REF_RING_SAMPLES   32768                 // ~2 s, a power of two
#define REF_RING_MASK      (REF_RING_SAMPLES - 1)
// What the amp still has queued when a write returns: the whole DMA ring (6 × 240 at 24 kHz).
#define SPK_DMA_QUEUED_16K (6 * 240 * 2 / 3)
// One writer (spk_task) and one reader (mic_task) that stays far behind the writer, so the
// samples are copied with no lock; only the two counters are read and written under s_ref_mux.
// No PSRAM access inside it: with interrupts off on a core while the other writes flash (cache
// off), that access stalls and the interrupt watchdog restarted her.
static int16_t *s_ref_ring;
// Mic frames (left, right, reference) from mic_task to feed_task: half a second.
#define MIC_Q_BYTES (VOICE_IN_RATE / 2 * 3 * sizeof(int16_t))
static StreamBufferHandle_t s_mic_q;
static volatile bool s_update_hold;       // an update is writing flash: feed nothing
static portMUX_TYPE s_ref_mux = portMUX_INITIALIZER_UNLOCKED;
static int64_t s_ref_written;      // reference samples ever written (under s_ref_mux)
static int64_t s_ref_written_us;   // when the amp took the last of them (under s_ref_mux)

// Down to 16 kHz for the ring: up 2 (zero-stuffed to 48 kHz), a 40-tap low-pass at 7 kHz,
// down 3, done as two 20-tap phases at 24 kHz. Her voice between 8 and 12 kHz used to fold
// into the band the echo cancelling works in (the mics hear nothing there), as noise it can
// never match. Coefficients: Kaiser (beta 6) windowed sinc, Q15, each phase summing to 1.
#define REF_LPF_PHASE  20
// Its delay, in 16 kHz samples ((40 - 1) / 2 at 48 kHz): ref_measure takes it into the pairing.
#define REF_LPF_DELAY_16K  6
static const int16_t REF_LPF[2][REF_LPF_PHASE] = {
    { -13, -21, 166, -67, -574, 727, 1016, -2877, -357, 13419,
      18417, 5996, -3325, -755, 1421, -165, -427, 161, 60, -34 },
    { -34, 60, 161, -427, -165, 1421, -755, -3325, 5996, 18417,
      13419, -357, -2877, 1016, 727, -574, -67, 166, -21, -13 },
};
#define REF_PIECE  (SPK_CHUNK_BYTES / (int)sizeof(int16_t))

static void ref_push(const int16_t *sp, int ns) {
    // The last REF_LPF_PHASE - 1 samples of the chunk before, then this one.
    static int16_t x[REF_LPF_PHASE - 1 + REF_PIECE];
    static int next;   // 48 kHz place of the next output, from this chunk's first sample
    static int16_t ref[REF_PIECE * 2 / 3 + 2];
    while (ns > 0) {
        const int take = ns < REF_PIECE ? ns : REF_PIECE;
        memcpy(x + REF_LPF_PHASE - 1, sp, (size_t)take * sizeof(int16_t));
        int k = 0;
        for (; (next >> 1) < take; next += 3) {
            const int16_t *c = REF_LPF[next & 1];
            const int16_t *in = x + REF_LPF_PHASE - 1 + (next >> 1);
            int32_t acc = 1 << 14;
            for (int j = 0; j < REF_LPF_PHASE; j++) acc += (int32_t)c[j] * in[-j];
            acc >>= 15;
            ref[k++] = (int16_t)(acc > 32767 ? 32767 : acc < -32768 ? -32768 : acc);
        }
        next -= 2 * take;
        memmove(x, x + take, (REF_LPF_PHASE - 1) * sizeof(int16_t));
        sp += take;
        ns -= take;

        const int64_t at = esp_timer_get_time();
        taskENTER_CRITICAL(&s_ref_mux);
        const int64_t w = s_ref_written;
        taskEXIT_CRITICAL(&s_ref_mux);
        for (int j = 0; j < k; j++) s_ref_ring[(w + j) & REF_RING_MASK] = ref[j];
        taskENTER_CRITICAL(&s_ref_mux);
        s_ref_written = w + k;
        s_ref_written_us = at;
        taskEXIT_CRITICAL(&s_ref_mux);
    }
}

// Hands one chunk to the amp and records what it took as the reference. Returns the bytes
// it took (fewer than n: the amp did not take all of it in time).
static size_t spk_write(int16_t *buf, size_t n, int *spk_fails) {
    size_t written = 0;
    esp_err_t wr = i2s_channel_write(s_tx_chan, buf, n, &written,
                                     pdMS_TO_TICKS(SPK_WRITE_TIMEOUT_MS));
    if (written) ref_push(buf, (int)(written / sizeof(int16_t)));
    if (wr == ESP_OK && written == n) {
        if (*spk_fails) {
            *spk_fails = 0;
            if (s_spk_fault) {
                s_spk_fault = false;
                status_set(SANDY_PART_VOICE, SANDY_ST_OK);
            }
        }
        return written;
    }
    if (++*spk_fails % SPK_FAILS_BEFORE_RESTART == 0) {
        // The rest of this chunk is lost; a wedged amp channel gets restarted.
        i2s_channel_disable(s_tx_chan);
        esp_err_t en = i2s_channel_enable(s_tx_chan);
        ESP_LOGW(TAG, "speaker write failed (%s, %u of %u bytes) — restarted (%s)",
                 esp_err_to_name(wr), (unsigned)written, (unsigned)n, esp_err_to_name(en));
        if (*spk_fails == SPK_FAILS_BEFORE_RESTART * 2 && !s_spk_fault) {
            s_spk_fault = true;
            status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
        }
    }
    return written;
}

// A reply's audio stopping this long is its end (shorter gaps keep the cushion)...
#define SPK_DRY_END_MS       300
// ...unless the server has not said end_turn yet: then it is a gap on the network, and she
// waits this long for the rest, still talking, before taking it as the end.
#define SPK_TURN_GAP_MAX_MS  3000

// spk_task, once a reply has played out: her after face for a moment, else listening.
static void spk_reply_done(void) {
    s_playing = false;
    s_out_level = 0;
    if (s_session_active) {
        if (s_after_mood < MOOD_COUNT) {
            VOICE_FACE(s_after_mood);
            s_after_until_ms = now_ms() + AFTER_FACE_MS;
        } else {
            VOICE_FACE(MOOD_FOCUSED);
        }
        VOICE_LED(LED_STATE_LISTENING);
    }
    s_after_mood = MOOD_COUNT;
    s_talk_mood = MOOD_HAPPY;
    // Per-reply health: rx≈played, dropped=0, gaps=0 is clean.
    ESP_LOGI(TAG, "playback report: rx=%u played=%u dropped=%u gaps=%d",
             (unsigned)s_spk_rx_bytes, (unsigned)s_spk_play_bytes,
             (unsigned)s_spk_drop_bytes, s_spk_gaps);
}

static int16_t s_silence[SPK_CHUNK_BYTES / sizeof(int16_t)];

#if SANDY_RADIO
static int  s_radio_level = 100;   // spk_task's: its duck now, moving toward the target
static bool s_radio_cushioned;     // spk_task's: playing (else filling to RADIO_PREBUF_BYTES)

// The radio's next `ns` samples into `out`, at its gain and its duck: RADIO_DUCK_PCT from the
// wake word to the call's end, faded out at a sleep timer's end. False: nothing to play.
// Never touches s_playing, s_played_ms or s_out_level: her face, her mouth and her barge-in
// stay hers. Into the echo reference like every sample the amp plays (spk_write).
static bool radio_chunk(int16_t *out, int ns) {
    if (!s_radio_stream) return false;
    if (s_radio_flush) {
        s_radio_flush = false;
        uint8_t tmp[256];
        while (xStreamBufferReceive(s_radio_stream, tmp, sizeof(tmp), 0) > 0) {}
        s_radio_cushioned = false;
        s_radio_fading = false;
        s_radio_level = 100;
    }
    const size_t want = (size_t)ns * sizeof(int16_t);
    const size_t avail = xStreamBufferBytesAvailable(s_radio_stream);
    if (!s_radio_cushioned && avail < RADIO_PREBUF_BYTES) return false;
    if (avail < want) {
        s_radio_cushioned = false;   // ran dry: fill the cushion again
        return false;
    }
    s_radio_cushioned = true;
    xStreamBufferReceive(s_radio_stream, out, want, 0);
    // Down within ~120 ms, back up over ~a second, out over RADIO_SLEEP_FADE_MS.
    const int target = s_radio_fading ? 0 : s_radio_confirm_at ? 0 : (s_session_active || s_wake_req) ? RADIO_DUCK_PCT : 100;
    if (s_radio_fading) {
        const int step = 100 * 40 / RADIO_SLEEP_FADE_MS + 1;
        s_radio_level = s_radio_level > step ? s_radio_level - step : 0;
        if (s_radio_level == 0) s_radio_flush = true;   // faded out: the rest is dropped
    } else if (s_radio_level > target) {
        s_radio_level = s_radio_level - 30 > target ? s_radio_level - 30 : target;
    } else if (s_radio_level < target) {
        s_radio_level = s_radio_level + 4 < target ? s_radio_level + 4 : target;
    }
    const int32_t g = s_radio_gain * s_radio_level;   // 0..10000
    for (int i = 0; i < ns; i++) out[i] = (int16_t)((int32_t)out[i] * g / 10000);
    return true;
}
#endif

// Nothing of hers to play: the radio if there is any, else silence, so the amp never stops.
static void spk_quiet(int *spk_fails) {
#if SANDY_RADIO
    const int ns = SPK_CHUNK_BYTES / (int)sizeof(int16_t);
    if (s_radio_mix && radio_chunk(s_radio_mix, ns)) {
        for (int i = 0; i < ns; i++) s_radio_mix[i] = spk_apply(s_radio_mix[i]);
        spk_write(s_radio_mix, SPK_CHUNK_BYTES, spk_fails);
        return;
    }
#endif
    spk_write(s_silence, sizeof(s_silence), spk_fails);
}

// ─── Her spoken status lines ───
// The pack is in the app image (main/CMakeLists.txt embeds main/clips/status_clips.bin when
// it exists), so it ships with every signed update and always matches this table. A build
// without it says nothing: the face and the banner carry each status alone.
#ifndef SANDY_STATUS_CLIPS
#define SANDY_STATUS_CLIPS 0
#endif
#if SANDY_STATUS_CLIPS
extern const uint8_t s_clips_start[] asm("_binary_status_clips_bin_start");
extern const uint8_t s_clips_end[] asm("_binary_status_clips_bin_end");
#endif

static const uint8_t *clips_pack(size_t *len) {
#if SANDY_STATUS_CLIPS
    *len = (size_t)(s_clips_end - s_clips_start);
    return s_clips_start;
#else
    *len = 0;
    return NULL;
#endif
}

// The shown status changed (any task, an event handler too): when it did, and that there is
// something to say. spk_task decides what and when.
static volatile bool s_say_pending;
static _Atomic int64_t s_say_shown_ms;
// spk_task's own.
static say_rules_t s_say_rules;
static clip_player_t s_say_clip;
static bool s_say_on;          // a line is being said
static int16_t *s_say_buf;     // one chunk (PSRAM); NULL: no pack in this build, never speaks

void voice_say_status(void) {
    s_say_shown_ms = now_ms();
    s_say_pending = true;
}

// spk_task, where silence would go: the next chunk of a status line, if one is due and the
// speaker is free. False: nothing said, play silence (or the radio).
static bool say_chunk(int *spk_fails) {
    if (!s_say_buf) return false;
    bool radio = false;
#if SANDY_RADIO
    // A closed radio's buffer plays on, low, until it is empty.
    radio = s_radio_active || (s_radio_stream && xStreamBufferBytesAvailable(s_radio_stream));
#endif
    const bool wake = s_wake_req;
    if (!say_rules_speaker_free(s_session_active, wake, s_playing,
                                xStreamBufferBytesAvailable(s_spk_stream) > 0, radio)) {
        // A call or the radio takes the speaker: the line stops where it is and is not
        // started again (it counts as said), so she never talks over him.
        s_say_on = false;
        return false;
    }
    if (!s_say_on) {
        if (!s_say_pending) return false;
        const int64_t now = now_ms();
        if (now - s_say_shown_ms < STATUS_SAY_SETTLE_MS) return false;   // settling: ask again
        s_say_pending = false;
        // The status shown now, not the one that asked: one that already cleared is not news.
        const sandy_status_t st = status_get();
        if (!say_rules_may_say(&s_say_rules, st, s_say_shown_ms, now)) return false;
        size_t len;
        const uint8_t *pack = clips_pack(&len);
        if (!clip_open(pack, len, status_id(st), &s_say_clip)) {
            ESP_LOGW(TAG, "no status clip for %s: shown, not said", status_id(st));
            return false;
        }
        say_rules_said(&s_say_rules, st, now);
        s_say_on = true;
        ESP_LOGI(TAG, "saying status %s", status_id(st));
    }
    const int ns = SPK_CHUNK_BYTES / (int)sizeof(int16_t);
    const int n = clip_next(&s_say_clip, s_say_buf, ns);
    if (n == 0) {
        s_say_on = false;
        return false;
    }
    // The volume he set, as for her replies; the amp's reference sees what it plays.
    for (int i = 0; i < n; i++) s_say_buf[i] = spk_apply(s_say_buf[i]);
    for (int i = n; i < ns; i++) s_say_buf[i] = 0;
    spk_write(s_say_buf, SPK_CHUNK_BYTES, spk_fails);
    return true;
}

// Drain server audio into the speaker; silence when there's nothing to play, so the amp's
// clock and the echo reference never stop.
static void spk_task(void *arg) {
    uint8_t buf[SPK_CHUNK_BYTES];
    bool playing = false;     // the amp is taking her audio now
    bool paused = false;      // ran dry with her turn still open: still talking, re-cushioning
    int64_t first_seen = 0;   // when data first appeared while idle
    int64_t last_stop = 0;    // when playback last went idle
    int64_t dry_since = 0;    // playing, but nothing arrived since then
    int spk_fails = 0;        // amp writes in a row that did not finish
    health_watch();
    for (;;) {
        health_feed();
        // Barge-in: dump the buffer; the DMA tail plays out, then silence.
        if (s_spk_flush) {
            s_spk_flush = false;
            while (xStreamBufferReceive(s_spk_stream, buf, sizeof(buf), 0) > 0) {}
            playing = false;
            paused = false;
            s_playing = false;
            first_seen = 0;
            last_stop = now_ms();
            if (s_session_active) {
                VOICE_FACE(MOOD_FOCUSED);
                VOICE_LED(LED_STATE_LISTENING);
            }
        }
        if (!playing) {
            size_t avail = xStreamBufferBytesAvailable(s_spk_stream);
            if (avail == 0) {
                first_seen = 0;
                if (paused) {
                    // The rest of the reply is late: wait while the turn is open, up to the cap.
                    if (!s_rx.turn_open || now_ms() - dry_since >= SPK_TURN_GAP_MAX_MS) {
                        paused = false;
                        spk_reply_done();
                    }
                } else {
                    s_playing = false;
                    // The after-reply face has been held long enough: back to listening.
                    if (s_after_until_ms && now_ms() >= s_after_until_ms) {
                        s_after_until_ms = 0;
                        if (s_session_active) VOICE_FACE(MOOD_FOCUSED);
                    }
                }
            } else if (first_seen == 0) {
                first_seen = now_ms();
            }
            // Start once cushioned, or after 250 ms so a short reply never sticks (half-duplex would stay muted).
            if (avail && (avail >= s_prebuf || (now_ms() - first_seen) > 250)) {
                playing = true;
                s_playing = true;
                dry_since = 0;
                if (!paused) {
                    s_after_until_ms = 0;
                    VOICE_FACE(s_talk_mood);    // talking face
                    VOICE_LED(LED_STATE_TALKING);
                }
                paused = false;
                // Restart right after a stop = audible mid-reply gap.
                if (last_stop && (now_ms() - last_stop) < 2000) {
                    s_spk_gaps++;
                    // انقطعت بنص الرد: بنكبّر المخزن فورًا.
                    s_calm_replies = 0;
                    if (s_prebuf < SPK_PREBUF_MAX) {
                        s_prebuf += SPK_PREBUF_STEP;
                        if (s_prebuf > SPK_PREBUF_MAX) s_prebuf = SPK_PREBUF_MAX;
                        if (s_prebuf > s_call_cushion_max) s_call_cushion_max = s_prebuf;
                        ESP_LOGI(TAG, "jitter buffer up to %u ms",
                                 (unsigned)(s_prebuf / 48));
                    }
                } else if (s_prebuf > SPK_PREBUF_MIN
                           && ++s_calm_replies >= SPK_CALM_REPLIES) {
                    s_calm_replies = 0;
                    s_prebuf -= SPK_PREBUF_STEP;
                    if (s_prebuf < SPK_PREBUF_MIN) s_prebuf = SPK_PREBUF_MIN;
                    ESP_LOGI(TAG, "jitter buffer down to %u ms",
                             (unsigned)(s_prebuf / 48));
                }
            } else {
                // Nothing of hers: a status line, else silence (or the radio), which paces this loop.
                if (!say_chunk(&spk_fails)) spk_quiet(&spk_fails);
                continue;
            }
        }
        // Never wait here: a pause in the writes is a pause on the amp the reference never saw.
        size_t n = xStreamBufferReceive(s_spk_stream, buf, sizeof(buf), 0) & ~(size_t)1;
        if (n) {
            dry_since = 0;
            int16_t *s = (int16_t *)buf;
            for (int i = 0; i < (int)(n / sizeof(int16_t)); i++) {
                s[i] = (int16_t)(((int32_t)s[i] * SPK_VOL_MUL) >> SPK_VOL_SHIFT);
            }
            // Runtime volume BEFORE the reference is taken, so the AEC sees what the amp plays.
            {
                int16_t *v = (int16_t *)buf;
                int64_t sum = 0;
                const int ns = (int)(n / sizeof(int16_t));
#if SANDY_RADIO
                // The radio under her voice; the mouth's level is hers alone.
                const bool radio = s_radio_mix && radio_chunk(s_radio_mix, ns);
#endif
                for (int i = 0; i < ns; i++) {
                    v[i] = spk_apply(v[i]);
                    sum += v[i] < 0 ? -v[i] : v[i];
#if SANDY_RADIO
                    if (radio) {
                        const int32_t m = (int32_t)v[i] + spk_apply(s_radio_mix[i]);
                        v[i] = (int16_t)(m > 32767 ? 32767 : m < -32768 ? -32768 : m);
                    }
#endif
                }
                // Mean level of these 40 ms, for the mouth.
                int lvl = ns ? (int)(sum / ns) / 30 : 0;
                s_out_level = lvl > 100 ? 100 : lvl;
            }
            const size_t took = spk_write((int16_t *)buf, n, &spk_fails);
            s_spk_play_bytes += took;
            s_played_ms += (int32_t)(took / (VOICE_OUT_RATE * 2 / 1000));
            continue;
        }
        // Dry: meanwhile silence, and after SPK_DRY_END_MS the amp stops taking her audio.
        if (!dry_since) dry_since = now_ms();
        s_out_level = 0;
        if (now_ms() - dry_since < SPK_DRY_END_MS) {
            spk_quiet(&spk_fails);
            continue;
        }
        playing = false;
        first_seen = 0;
        last_stop = now_ms();
        if (s_rx.turn_open) {
            paused = true;    // a gap: the cushion fills again before she goes on
            continue;
        }
        spk_reply_done();
    }
}

// The pairing of mic and reference samples: mic sample c goes with reference sample
// c + s_ref_offset, the one the amp plays at the moment c is heard, plus VOICE_REF_LEAD_MS
// so the reference stays ahead of its echo. Measured from both I2S clocks (ref_measure),
// set once they run, again as each call opens, and whenever it slips between replies.
static int64_t s_ref_offset;
static bool s_ref_aligned;
static volatile bool s_ref_realign;   // the session manager asks; mic_task sets it

// mic_task, after each read: where the amp is now against how many mic samples are in.
// The last second of readings must agree before the pairing is set or moved: one reading
// wobbles by up to a DMA buffer (10 ms, 160 samples), their mean by a few samples.
#define REF_READINGS   10
static void ref_measure(int64_t mic_heard) {
    static int64_t seen[REF_READINGS];
    static int at, n;   // next slot; readings held, up to REF_READINGS
    taskENTER_CRITICAL(&s_ref_mux);
    const int64_t w = s_ref_written, w_us = s_ref_written_us;
    taskEXIT_CRITICAL(&s_ref_mux);
    if (!w_us) return;
    // The ring place of the sample on the amp now; the low-pass put each one a few places on.
    const int64_t playing = w - SPK_DMA_QUEUED_16K + REF_LPF_DELAY_16K +
                            (esp_timer_get_time() - w_us) * VOICE_IN_RATE / 1000000;
    seen[at] = playing - mic_heard;
    at = (at + 1) % REF_READINGS;
    if (n < REF_READINGS && ++n < REF_READINGS) return;
    int64_t lo = seen[0], hi = seen[0], sum = 0;
    for (int i = 0; i < REF_READINGS; i++) {
        if (seen[i] < lo) lo = seen[i];
        if (seen[i] > hi) hi = seen[i];
        sum += seen[i];
    }
    if (hi - lo > 240) return;   // moving: a stall just now, wait for it to settle
    const int64_t offset = sum / REF_READINGS + VOICE_REF_LEAD_MS * VOICE_IN_RATE / 1000;
    // Between replies a stall that cost either side samples is taken back; never while she
    // talks, where a jump costs the cancelling what it has learned.
    const bool quiet = !s_playing && now_ms() - s_last_rx_audio_ms > 1000;
    const int64_t off_by = offset - s_ref_offset;
    if (s_ref_aligned && !s_ref_realign && !(quiet && (off_by > 80 || off_by < -80))) return;
    if (s_ref_aligned && off_by) {
        ESP_LOGI(TAG, "echo reference realigned (moved %+lld samples)", (long long)off_by);
    } else if (!s_ref_aligned) {
        ESP_LOGI(TAG, "echo reference aligned to the amp's clock");
    }
    s_ref_offset = offset;
    s_ref_aligned = true;
    s_ref_realign = false;
}

// mic_task: the reference for mic samples [c, c + n): silence where the ring has none.
static void ref_pair(int64_t c, int16_t *out, int n) {
    memset(out, 0, (size_t)n * sizeof(int16_t));
    if (!s_ref_aligned) return;
    const int64_t from = c + s_ref_offset;
    taskENTER_CRITICAL(&s_ref_mux);
    const int64_t w = s_ref_written;
    taskEXIT_CRITICAL(&s_ref_mux);
    // Kept a second clear of the writer, which may be filling the oldest slots right now.
    for (int i = 0; i < n; i++) {
        const int64_t r = from + i;
        if (r < w && r >= w - REF_RING_SAMPLES / 2) out[i] = s_ref_ring[r & REF_RING_MASK];
    }
}

// The audio front end (esp-sr AFE), set up once: input "MMR" = left mic, right mic, the
// reference. Echo cancelling, the two mics separated into one voice (BSS), voice activity
// and the wake word run in one pipeline tuned for exactly this chip. False when it cannot
// start (no models, no memory): she stays deaf rather than streaming the room.
static bool afe_init(void) {
    s_models = esp_srmodel_init("model");
    afe_config_t *cfg = afe_config_init("MMR", s_models, AFE_TYPE_SR, AFE_MODE_HIGH_PERF);
    if (!cfg) {
        ESP_LOGE(TAG, "audio front end: no configuration");
        return false;
    }
    cfg->wakenet_init = cfg->wakenet_model_name != NULL;
    cfg->wakenet_mode = DET_MODE_90;
    // A fixed gain follows it (VOICE_MIC_GAIN_SHIFT): the levels below were tuned on that.
    cfg->agc_init = false;
    // Always the microphone's channel. Left to itself it hands the choice to the wake word
    // from the second wake on, and that channel came out flat: she woke and heard nothing.
    cfg->fixed_output_channel = true;
    cfg->vad_min_noise_ms = VOICE_VAD_END_MS;
    cfg->memory_alloc_mode = AFE_MEMORY_ALLOC_MORE_PSRAM;
    cfg->afe_perferred_core = 1;
    cfg->afe_perferred_priority = 7;
    s_wake_ready = cfg->wakenet_init;
    s_afe = esp_afe_handle_from_config(cfg);
    s_afe_data = s_afe ? s_afe->create_from_config(cfg) : NULL;
#if ENABLE_REMOTE
    afe_config_print(cfg);   // dev: the echo settings in force, for the echo probe's report
#endif
    afe_config_free(cfg);
    if (!s_afe_data) {
        ESP_LOGE(TAG, "audio front end did not start (psram free=%u)",
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
        return false;
    }
    s_afe_feed_chunk = s_afe->get_feed_chunksize(s_afe_data);
    ESP_LOGI(TAG, "audio front end up: %d samples x %d channels, wake word %s",
             s_afe_feed_chunk, s_afe->get_feed_channel_num(s_afe_data),
             s_wake_ready ? "on" : "OFF");
    s_afe->print_pipeline(s_afe_data);
    return true;
}


// Queue mic audio for the uplink; never blocks or touches the socket (a
// blocking write on a weak link made esp_websocket_client drop the whole call).
// When full, drop the NEWEST audio so what is queued stays in order.
static void mic_send(const void *pcm, size_t bytes) {
    if (!s_tx_stream || !s_authed) return;
    size_t room = xStreamBufferSpacesAvailable(s_tx_stream);
    if (room < bytes) {
        s_tx_drop_bytes += bytes;
        return;
    }
    xStreamBufferSend(s_tx_stream, pcm, bytes, 0);
}

// A socket write can take far past the watchdog's ten seconds on a link that drips: the poll
// waits TX_SEND_TIMEOUT_MS, the TLS write the socket's own timeout (ten seconds, partial writes
// retried), and a failed write then waits for the client's lock with no limit while its task
// reads. So the two sends are not watched; instead the time a send began is kept, and the
// session manager hangs up and calls again when one has hung past TX_STUCK_MS.
// After the longest a send can take: its wait for the TLS turn (TURN_WAIT_MAX_MS, 12 s,
// sandy_ws_tls.c) and then its own write (TX_SEND_TIMEOUT_MS).
#define TX_STUCK_MS  30000
static _Atomic int64_t s_tx_send_since;   // 0: no send in progress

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
static void ws_tx_task(void *arg) {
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
        size_t queued_now = xStreamBufferBytesAvailable(s_tx_stream);
        while (queued_now > TX_MAX_LATENCY_BYTES + s_tx_protected) {
            size_t drop = xStreamBufferReceive(s_tx_stream, chunk,
                                               TX_CHUNK_BYTES, 0);
            if (drop == 0) break;
            s_tx_stale_bytes += drop;
            queued_now -= drop;
        }

        // Zero timeout inside the lock, so teardown never waits on a silent mic.
        size_t n = xStreamBufferReceive(s_tx_stream, chunk, TX_CHUNK_BYTES, 0);
        if (n) {
            s_tx_protected = s_tx_protected > n ? s_tx_protected - (uint32_t)n : 0;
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

// Internal SRAM after every call vs. the first call: a leak keeps falling,
// fragmentation settles.
static void session_heap_report(void) {
    static uint32_t s_first_free;
    static uint32_t s_sessions;

    uint32_t freeb = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    uint32_t large = (uint32_t)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL);
    s_sessions++;
    if (s_first_free == 0) s_first_free = freeb;

    ESP_LOGI(TAG, "session %u done: internal free=%u largest=%u  (%+d since first)",
             (unsigned)s_sessions, (unsigned)freeb, (unsigned)large,
             (int)freeb - (int)s_first_free);
}

// ── Uplink: speech, not the room ──
// The front end says when it is speech; a hangover keeps trailing words and lets the
// server see the quiet that ends the turn.
#define TX_HANGOVER_MS      900

static _Atomic int64_t s_tx_open_until;   // proc_task reads, the session manager clears

// proc_task, its only reader and writer: the held audio dropped, read empty rather than reset
// (sandy_psram.h).
static void preroll_drop(void) {
    if (!s_preroll) return;
    uint8_t tmp[512];
    while (xStreamBufferReceive(s_preroll, tmp, sizeof(tmp), 0) > 0) {}
}

// Send audio captured while connecting before the live frame.
static void preroll_flush(void) {
    if (!s_preroll) return;
    uint8_t tmp[1024];
    size_t n, total = 0;
    while ((n = xStreamBufferReceive(s_preroll, tmp, sizeof(tmp), 0)) > 0) {
        mic_send(tmp, n);
        s_tx_protected += (uint32_t)n;   // the catch-up rule leaves these alone
        total += n;
    }
    if (total) ESP_LOGI(TAG, "sent %u ms of held audio first", (unsigned)(total / 32));
}

// Someone talks over her: silence her here at once (no round trip), and tell the server.
static void barge_in(const char *why) {
    ESP_LOGI(TAG, "barge-in: %s", why);
    rx_barge(&s_rx, now_ms(), SPK_SQUELCH_MAX_MS);   // muted until "interrupted" or end_turn
    s_spk_flush = true;
    // End the half-duplex tail now, but keep it a time: zero sent the no-reply check back to
    // the call's opening, so stopping her after ninety seconds hung the call up.
    s_last_rx_audio_ms = now_ms() - VOICE_HALF_DUPLEX_TAIL_MS;
    s_session_voice_ms = now_ms();
    s_barge_pending = true;
}

// The front end works at full headroom; this fixed gain (saturating) brings its output
// to the level the thresholds and the server expect. Returns the mean level.
static int apply_gain(const int16_t *in, int16_t *out, int n) {
    int64_t sum_abs = 0;
    for (int i = 0; i < n; i++) {
        int32_t v = (int32_t)in[i] << (16 - VOICE_MIC_GAIN_SHIFT);
        if (v > 32767) v = 32767;
        else if (v < -32768) v = -32768;
        out[i] = (int16_t)v;
        sum_abs += (v < 0) ? -v : v;
    }
    return (int)(sum_abs / (n ? n : 1));
}

// Hands the mic task's frames (left, right, reference) to the front end in its chunk size.
// Its own task: feed() can hold for tens of ms, and the mic must never wait for it.
static void feed_task(void *arg) {
    const size_t chunk = (size_t)s_afe_feed_chunk * 3 * sizeof(int16_t);
    int16_t *feed = malloc(chunk);
    if (!feed) {
        ESP_LOGE(TAG, "front-end feed buffer alloc failed");
        status_set(SANDY_PART_VOICE, SANDY_ST_LOW_MEMORY);
        vTaskDelete(NULL);
        return;
    }
    size_t fill = 0;
    health_watch();
    for (;;) {
        health_feed();
        fill += xStreamBufferReceive(s_mic_q, (uint8_t *)feed + fill, chunk - fill,
                                     pdMS_TO_TICKS(1000));
        if (fill < chunk) continue;
        fill = 0;
        if (s_update_hold) continue;
        echo_probe_feed(feed, s_afe_feed_chunk);
        s_afe->feed(s_afe_data, feed);
    }
}

// Reads both mics, applies each one's gain and mute, pairs each sample with the reference
// (what the amp played as it was heard) and queues them for feed_task.
static void mic_task(void *arg) {
    // Stereo: 2 int32 slots per frame.
    int32_t *raw = malloc(MIC_FRAME_SAMPLES * 2 * sizeof(int32_t));
    int16_t *frames3 = malloc((size_t)MIC_FRAME_SAMPLES * 3 * sizeof(int16_t));
    int16_t *ref = malloc((size_t)MIC_FRAME_SAMPLES * sizeof(int16_t));
    if (!raw || !frames3 || !ref) {
        // The allocations fail independently; free all (free(NULL) is a no-op).
        free(raw);
        free(frames3);
        free(ref);
        ESP_LOGE(TAG, "mic buffers alloc failed");
        status_set(SANDY_PART_VOICE, SANDY_ST_LOW_MEMORY);   // S4.2: no subsystem fails silently
        vTaskDelete(NULL);
        return;
    }
    // Mic samples read since boot: a sample's number is its moment on the mic's clock.
    static int64_t s_mic_heard;
    // A high-pass per mic (second-order Butterworth at VOICE_MIC_HPF_HZ): takes the DC off,
    // and the Wi-Fi's own transmit bursts, which reach the mics as a rumble under 300 Hz.
    float hb0, hb1, hb2, ha1, ha2;
    {
        const float w = 2.0f * (float)M_PI * VOICE_MIC_HPF_HZ / VOICE_IN_RATE;
        const float c = cosf(w), al = sinf(w) / (2.0f * 0.70710678f), a0 = 1.0f + al;
        hb0 = (1.0f + c) / 2.0f / a0;
        hb1 = -(1.0f + c) / a0;
        hb2 = hb0;
        ha1 = -2.0f * c / a0;
        ha2 = (1.0f - al) / a0;
    }
    float hx1[2] = {0}, hx2[2] = {0}, hy1[2] = {0}, hy2[2] = {0};
    bool first_frame = true;
    int64_t failing_since = 0;   // first failed read of the current run, 0 = reading fine
    int restarts = 0;            // channel restarts without a good read in between
#if ENABLE_SERVO
    int32_t ear_prev_l = 0, ear_prev_r = 0;
#endif

    health_watch();
    for (;;) {
        health_feed();
        size_t bytes_read = 0;
        // Bounded wait so a wedged I2S stays observable.
        esp_err_t rd = i2s_channel_read(s_rx_chan, raw, MIC_FRAME_SAMPLES * 2 * sizeof(int32_t),
                                        &bytes_read, pdMS_TO_TICKS(1000));
        if (rd != ESP_OK) {
            // A timeout already waited; any other error returns at once and would spin.
            if (rd != ESP_ERR_TIMEOUT) vTaskDelay(pdMS_TO_TICKS(10));
            if (!failing_since) {
                failing_since = now_ms();
                ESP_LOGW(TAG, "mic read failed (%s)", esp_err_to_name(rd));
            } else if (now_ms() - failing_since > MIC_RESTART_AFTER_MS) {
                // Still failing: restart the mic channel, and say so once it stays dead.
                failing_since = now_ms();
                i2s_channel_disable(s_rx_chan);
                esp_err_t en = i2s_channel_enable(s_rx_chan);
                ESP_LOGW(TAG, "mic restarted (%s), try %d", esp_err_to_name(en), restarts + 1);
                if (++restarts == MIC_RESTARTS_BEFORE_FAULT) {
                    s_mic_fault = true;
                    status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
                }
            }
            continue;
        }
        if (failing_since) {
            ESP_LOGI(TAG, "mic reading again");
            failing_since = 0;
            restarts = 0;
            if (s_mic_fault) {
                s_mic_fault = false;
                status_set(SANDY_PART_VOICE, SANDY_ST_OK);
            }
        }
        if (first_frame) {
            first_frame = false;
            // Missing from a boot log = I2S RX delivers nothing (wiring/config).
            ESP_LOGI(TAG, "mic up (first frame, %u bytes)", (unsigned)bytes_read);
        }
        int frames = bytes_read / (2 * sizeof(int32_t));
        // Mic samples heard before this block; the block's last one was heard just now.
        const int64_t heard = s_mic_heard;
        s_mic_heard += frames;
        ref_measure(s_mic_heard);
        // The reference for this block: what the amp played as each sample was heard.
        ref_pair(heard, ref, frames);
        // Snapshot controls once per frame so a change can't split a block.
        const int  gain_l  = mic_get_gain(MIC_LEFT);
        const int  gain_r  = mic_get_gain(MIC_RIGHT);
        const bool mute_l  = mic_is_muted(MIC_LEFT);
        const bool mute_r  = mic_is_muted(MIC_RIGHT);
        int64_t sum_sq_l = 0, sum_sq_r = 0;   // per-mic level, for the meters
#if ENABLE_SERVO
        int64_t sum_dl = 0, sum_dr = 0;
#endif
        for (int i = 0; i < frames; i++) {
            // 24-bit data left-justified in 32-bit slots: >>16 keeps full headroom.
            int32_t in[2] = {
                mic_apply(raw[2 * i]     >> 16, gain_l, mute_l),
                mic_apply(raw[2 * i + 1] >> 16, gain_r, mute_r),
            };
            int16_t ch[2];
            for (int c = 0; c < 2; c++) {
                const float x = (float)in[c];
                const float y = hb0 * x + hb1 * hx1[c] + hb2 * hx2[c] - ha1 * hy1[c] - ha2 * hy2[c];
                hx2[c] = hx1[c]; hx1[c] = x;
                hy2[c] = hy1[c]; hy1[c] = y;
                ch[c] = (int16_t)(y > 32767.0f ? 32767 : y < -32768.0f ? -32768 : (int32_t)y);
            }
            sum_sq_l += (int64_t)ch[0] * ch[0];
            sum_sq_r += (int64_t)ch[1] * ch[1];
#if ENABLE_SERVO
            // Ears keep the higher-gain view for L/R resolution (she's silent during the wake word).
            int32_t le = raw[2 * i]     >> VOICE_MIC_GAIN_SHIFT;
            int32_t re = raw[2 * i + 1] >> VOICE_MIC_GAIN_SHIFT;
            sum_dl += (le > ear_prev_l) ? (le - ear_prev_l) : (ear_prev_l - le);
            sum_dr += (re > ear_prev_r) ? (re - ear_prev_r) : (ear_prev_r - re);
            ear_prev_l = le;
            ear_prev_r = re;
#endif
            frames3[3 * i]     = ch[0];
            frames3[3 * i + 1] = ch[1];
            frames3[3 * i + 2] = ref[i];
        }
        // To the feeder; never wait here, or the mic's DMA overruns and samples are lost.
        const size_t want = (size_t)frames * 3 * sizeof(int16_t);
        if (xStreamBufferSpacesAvailable(s_mic_q) >= want) {
            xStreamBufferSend(s_mic_q, frames3, want, 0);
        } else {
            // The feeder fell half a second behind (core 1 too busy): this block is lost,
            // mic and reference together, so the pairing holds.
            static int64_t s_drop_logged;
            if (now_ms() - s_drop_logged > 5000) {
                s_drop_logged = now_ms();
                ESP_LOGW(TAG, "echo cancelling fell behind — a mic block dropped");
            }
        }
#if ENABLE_SERVO
        s_ear_l = (s_ear_l * 3 + (int)(sum_dl / (frames ? frames : 1))) / 4;
        s_ear_r = (s_ear_r * 3 + (int)(sum_dr / (frames ? frames : 1))) / 4;
#endif
        // Per-mic RMS post-gain/mute, so testing one mic at a time shows the truth.
        if (frames > 0) {
            mic_report_levels((int)sqrt((double)(sum_sq_l / frames)),
                              (int)sqrt((double)(sum_sq_r / frames)));
        }
    }
}

// The bar his speech must clear: VOICE_NEAR_PCT of how loud he is, between VOICE_NEAR_MIN
// and VOICE_NEAR_MAX (a loud close wake word left his normal voice under it all call).
static int near_bar(int caller_level) {
    int bar = caller_level * VOICE_NEAR_PCT / 100;
    if (bar < VOICE_NEAR_MIN) bar = VOICE_NEAR_MIN;
    if (bar > VOICE_NEAR_MAX) bar = VOICE_NEAR_MAX;
    return bar;
}

// Reads the front end: one clean voice, whether it is speech, and the wake word. Opens
// the session on the wake word, sends speech up, and while she talks a voice over her
// (her own echo is already removed here) stops her at once.
static void proc_task(void *arg) {
    const int chunk = s_afe->get_fetch_chunksize(s_afe_data);
    int16_t *out = malloc((size_t)chunk * sizeof(int16_t));
    if (!out) {
        ESP_LOGE(TAG, "voice buffer alloc failed");
        status_set(SANDY_PART_VOICE, SANDY_ST_LOW_MEMORY);
        vTaskDelete(NULL);
        return;
    }
    int64_t last_diag = 0;
    int speech_ms = 0;   // near speech over her playing, unbroken so far
    // The last ~1.5 s of levels: the wake word's loudness is taken from it.
    enum { LEVEL_SLOTS = 48 };
    int levels[LEVEL_SLOTS] = {0};
    int level_at = 0;
    int caller_level = 0;              // how loud the caller is (wake word, then their speech)
    int near_level = VOICE_NEAR_MIN;   // VOICE_NEAR_PCT of it
    bool was_talking = false;          // she was talking on the last chunk
#if SANDY_RADIO
    int confirm_ms = 0;                // his speech since a wake word over the radio
    int radio_turn = -1;               // the neck's angle, kept until his words come
#endif

    health_watch();
    for (;;) {
        health_feed();
        // Returns within 2 s even with no audio.
        afe_fetch_result_t *res = s_afe->fetch(s_afe_data);
        if (!res || res->ret_value == ESP_FAIL || !res->data || res->data_size <= 0) {
            // A failing fetch returns at once: yield, or this spins on Wi-Fi's core.
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }
        int frames = res->data_size / (int)sizeof(int16_t);
        if (frames > chunk) frames = chunk;
        bool wake = res->wakeup_state == WAKENET_DETECTED;
#if SANDY_RADIO
        if (wake && !s_session_active && now_ms() < s_radio_wake_from_ms) {
            // The radio's socket is connecting or just up: what woke her is the handshake, not
            // him (RADIO_WAKE_AFTER_MS). It does not set his loudness either.
            ESP_LOGI(TAG, "wake word ignored: the radio is still connecting");
            wake = false;
        }
#endif
        int avg = apply_gain(res->data, out, frames);
        levels[level_at] = avg;
        level_at = (level_at + 1) % LEVEL_SLOTS;
        if (wake) {
            // How loud the caller is, from the wake word they just said.
            int peak = 0;
            for (int i = 0; i < LEVEL_SLOTS; i++) if (levels[i] > peak) peak = levels[i];
            caller_level = peak;
            near_level = near_bar(caller_level);
            ESP_LOGI(TAG, "wake level %d -> near bar %d (channel %d)", peak, near_level,
                     res->trigger_channel_id);
        }
        // Speech, and from the caller: another room's voices stay below the bar.
        const bool vad = res->vad_state == VAD_SPEECH;
        // Listening, the other side of his conversation counts too: a lower bar (the TV
        // across the room stays under it; the server's own far filter is lower as well).
        const int heard_level = s_rx.mode == CALL_LISTEN
                                    ? near_level * VOICE_LISTEN_NEAR_PCT / 100 : near_level;
        const bool speech = vad && avg >= heard_level;
        if (speech && caller_level) {
            // Follow the caller as they move: only their own speech (above the bar) moves it.
            caller_level = (caller_level * 15 + avg) / 16;
            near_level = near_bar(caller_level);
        }
        // Only over her audible playing, and only unbroken: a chunk under the bar starts it
        // again. Counted from before her reply, or across gaps, it stopped her as soon as she
        // began (her own echo and the Wi-Fi's rumble pass the bar in short bursts, 256 ms at
        // most in the probe's recordings).
        // Over her, the bar is the caller's own loudness, not a share of it: what is left of
        // her echo sits well under it, a person talking over her does not.
        int barge_level = caller_level * VOICE_BARGE_PCT / 100;
        if (barge_level < near_level) barge_level = near_level;
        if (vad && avg >= barge_level && s_playing && s_played_ms >= VOICE_BARGE_AFTER_MS) {
            speech_ms += frames * 1000 / VOICE_IN_RATE;
        } else {
            speech_ms = 0;
        }
        const size_t bytes = (size_t)frames * sizeof(int16_t);
        bool sandy_talking = s_playing ||
                             (now_ms() - s_last_rx_audio_ms) < VOICE_HALF_DUPLEX_TAIL_MS;
        const bool probe_talking = sandy_talking;
        bool barged = false;


        if (!s_session_active) {
            // Woken, the call not open yet (freeing memory, waiting out an update check, the
            // socket): keep what is said, or the start of the question is lost.
            if ((s_wake_req || s_radio_confirm_at) && s_preroll) xStreamBufferSend(s_preroll, out, bytes, 0);
            if (wake) {
                ESP_LOGI(TAG, "wake word detected");
                // Over a radio that plays, the song itself may have woken her: it goes silent,
                // still open, and only his words ask for the call (RADIO_WAKE_CONFIRM_MS).
#if SANDY_RADIO
                const bool over_radio =
                    RADIO_SOCKET() && s_authed && now_ms() >= s_radio_wake_from_ms;
                if (over_radio) {
                    s_radio_confirm_at = now_ms();
                    confirm_ms = 0;
                    radio_turn = -1;
                    ESP_LOGI(TAG, "wake word over the radio: it goes quiet, waiting for his words");
                }
#else
                const bool over_radio = false;
#endif
                preroll_drop();  // fresh capture
                // Local "heard you" cue, independent of the network.
#if ENABLE_BUZZER
                s_wake_tone_until = now_ms() + VOICE_WAKE_TONE_MS;
                buzzer_play(MELODY_CURIOUS);
#endif
#if ENABLE_FACE
                face_set_mood(MOOD_CURIOUS);
#endif
#if ENABLE_SERVO
                // Turn toward the caller: ±10% L/R imbalance already means full swing.
                int tot = s_ear_l + s_ear_r;
                if (tot > 0) {
                    int bal = ((s_ear_r - s_ear_l) * 100) / tot;   // -100 .. +100
                    if (VOICE_EARS_INVERT) bal = -bal;
                    int off = bal * VOICE_EARS_SWING / 10;
                    if (off >  VOICE_EARS_SWING) off =  VOICE_EARS_SWING;
                    if (off < -VOICE_EARS_SWING) off = -VOICE_EARS_SWING;
#if SANDY_RADIO
                    if (over_radio) radio_turn = 90 + off;   // turns once he speaks
#endif
                    if (!over_radio) {
                        s_turn_by = now_ms() + VOICE_TURN_LATEST_MS;
                        s_turn_to = 90 + off;
                    }
                    ESP_LOGI(TAG, "ears: l=%d r=%d bal=%d -> angle=%d",
                             s_ear_l, s_ear_r, bal, 90 + off);
                }
#endif
                events_add("wake", over_radio ? "over_radio" : "heard", NULL);
                if (!over_radio) s_wake_req = true;   // last: the session manager acts on it at once
            }
#if SANDY_RADIO
            if (s_wake_req) s_radio_confirm_at = 0;   // a call asked for some other way
            if (s_radio_confirm_at && !s_wake_req) {
                const int64_t since = now_ms() - s_radio_confirm_at;
                if (since >= RADIO_CONFIRM_SETTLE_MS && vad && avg >= VOICE_NEAR_MIN) {
                    confirm_ms += frames * 1000 / VOICE_IN_RATE;
                }
                if (confirm_ms >= RADIO_CONFIRM_SPEECH_MS) {
                    // His words: the call opens as always, the radio closes for it.
                    ESP_LOGI(TAG, "his words after the wake word: the call opens");
                    events_add("wake", "radio_words", NULL);
                    s_radio_confirm_at = 0;
                    if (radio_turn >= 0) {
                        s_turn_by = now_ms() + VOICE_TURN_LATEST_MS;
                        s_turn_to = radio_turn;
                    }
                    s_wake_req = true;
                } else if (since >= RADIO_WAKE_CONFIRM_MS) {
                    // Nothing from him: it was the song. The radio comes back up where it is.
                    ESP_LOGI(TAG, "no words after the wake word: the radio plays on");
                    events_add("wake", "radio_song", NULL);
                    s_radio_confirm_at = 0;
                    preroll_drop();
                    VOICE_FACE(MOOD_IDLE);
                }
            }
#endif
        } else {
            if (wake && sandy_talking) {
#if ENABLE_BUZZER
                buzzer_play(MELODY_CURIOUS);
#endif
                barge_in("wake word");
                barged = true;
                sandy_talking = false;
            }
            if (wake && s_rx.mode == CALL_LISTEN && !sandy_talking) {
                // Her name while she listens: he is done.
#if ENABLE_BUZZER
                buzzer_play(MELODY_YES);
#endif
                s_listen_end_pending = true;
            }
            // Speech or her own audio keeps the session alive.
            if (speech || sandy_talking) s_session_voice_ms = now_ms();
            if (s_authed && s_preroll_due) {
                // auth_ok just arrived: send the preroll now.
                s_preroll_due = false;
                preroll_flush();
            }
            // She stopped with speech held that never became a barge-in: it was said over
            // her, so it must not go up as the start of the next thing said.
            if (s_authed && was_talking && !sandy_talking && !barged && s_preroll) {
                preroll_drop();
            }
            was_talking = sandy_talking;
            if (!s_authed) {
                // Connecting or reconnecting: kept, and flushed once authed.
                if (speech && !sandy_talking) s_tx_open_until = now_ms() + TX_HANGOVER_MS;
                if (s_preroll && rx_keep_while_down(s_call_authed, now_ms() < s_tx_open_until,
                                                    sandy_talking)) {
                    xStreamBufferSend(s_preroll, out, bytes, 0);
                }
            } else if (sandy_talking) {
                // Held until it is clearly a person (VOICE_BARGE_MS), then she stops here and
                // what was held goes up first, so the start of the interruption isn't lost.
                if (!speech) {
                    preroll_drop();
                } else {
                    if (s_preroll) xStreamBufferSend(s_preroll, out, bytes, 0);
                    if (speech_ms >= VOICE_BARGE_MS) {
                        barge_in("voice");
                        barged = true;
                        preroll_flush();
                        s_tx_open_until = now_ms() + TX_HANGOVER_MS;
                    }
                }
            } else if (speech || now_ms() < s_tx_open_until) {
                if (speech && now_ms() >= s_tx_open_until && res->vad_cache_size > 0) {
                    // The start of the word the detector needed before it was sure.
                    const int16_t *cache = res->vad_cache;
                    int left = res->vad_cache_size / (int)sizeof(int16_t);
                    while (left > 0) {
                        int n = left < chunk ? left : chunk;
                        apply_gain(cache, out, n);
                        mic_send(out, (size_t)n * sizeof(int16_t));
                        cache += n;
                        left -= n;
                    }
                    apply_gain(res->data, out, frames);
                }
                if (speech) s_tx_open_until = now_ms() + TX_HANGOVER_MS;
                mic_send(out, bytes);
            }
        }
        echo_probe_out(res->data, frames, probe_talking, vad, speech, avg, near_level, barged);

        int64_t t = now_ms();
        if (t - last_diag > 1500) {
            last_diag = t;
            ESP_LOGI(TAG, "diag mic=%d vad=%d near=%d bar=%d session=%d authed=%d talking=%d "
                     "afe_free=%.2f mic_ovf=%u int=%u psram=%u",
                     avg, (int)vad, (int)speech, near_level, (int)s_session_active,
                     (int)s_authed, (int)sandy_talking, res->ringbuff_free_pct,
                     (unsigned)s_mic_overruns,
                     (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                     (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
        }
    }
}

// Empties the uplink buffer from the reading side, under s_ws_mutex like ws_tx_task's reads:
// xStreamBufferReset is not safe while proc_task may be writing (mic_send), a read is.
static void tx_stream_drain(void) {
    if (!s_tx_stream) return;
    uint8_t tmp[256];
    while (xStreamBufferReceive(s_tx_stream, tmp, sizeof(tmp), 0) > 0) {}
}

// The voice socket's own transports (sandy_ws_tls.c), freed after the client that used them.
static esp_transport_list_handle_t s_ws_transports;
static void ws_transports_free(void) {
    if (s_ws_transports) esp_transport_list_destroy(s_ws_transports);
    s_ws_transports = NULL;
}

// Fresh WS client per session (stop()+start() failed to reconnect); s_ws_mutex
// keeps mic_send() off a client being torn down.
static bool ws_open(void) {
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

static void ws_close(void) {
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

bool voice_play_local_pcm(const int16_t *pcm, size_t bytes) {
    // Same buffer as the cloud voice, so a local sound proves the real path.
    if (!s_spk_stream || !s_spk_wr_lock || !pcm || bytes == 0) return false;
    if (xSemaphoreTake(s_spk_wr_lock, pdMS_TO_TICKS(200)) != pdTRUE) return false;
    bool ok = xStreamBufferSpacesAvailable(s_spk_stream) >= bytes &&
              xStreamBufferSend(s_spk_stream, pcm, bytes, 0) == bytes;
    xSemaphoreGive(s_spk_wr_lock);
    return ok;
}

// A call opens: its playback is counted from here (call_play_report).
static void call_play_start(void) {
    s_call_gaps0 = s_spk_gaps;
    s_call_drop0 = s_spk_drop_bytes;
    s_call_cushion_max = s_prebuf;
    s_call_wait_max_ms = 0;
    s_rx_piece_ms = 0;
}

// What the call's playback was, for the event that ends it (23 Dec 2026: her sound came choppy
// with the server sending it with no error, and these numbers were only on the cable).
// "gaps": her audio stopped and started again inside a reply; "lost": bytes of hers that did not
// fit the buffer; "wait": the longest ms between two pieces of one reply; "cushion": the most
// ms the buffer filled before playing; "rssi": the Wi-Fi's signal as the call ends.
static void call_play_report(char *out, size_t cap) {
    snprintf(out, cap, "gaps %d lost %u wait %d cushion %u rssi %d",
             s_spk_gaps - s_call_gaps0, (unsigned)(s_spk_drop_bytes - s_call_drop0),
             (int)s_call_wait_max_ms, (unsigned)(s_call_cushion_max / (VOICE_OUT_RATE * 2 / 1000)),
             wifi_sandy_rssi());
}

// The one way a session ends. Releases, in order: socket, network claim,
// command model, face. `why` is kept as the call's end event (sandy_events.h), with the
// call's playback and the socket's last error.
static void session_end(const char *why) {
    char err[96];
    ws_err_take(err, sizeof(err));
    char d[160];
    call_play_report(d, sizeof(d));
    if (err[0]) {
        const size_t n = strlen(d);
        snprintf(d + n, sizeof(d) - n, "; %s", err);
    }
    events_add("call", why, d);
    s_session_active = false;
    VOICE_SESSION(false);
    s_link_lost_ms = 0;
    // A close frame plus the client's stop: bounded by its network timeout, not by us.
    health_unwatch();
    ws_close();
    health_watch();
    net_release(NET_OWNER_VOICE);   // socket gone: updates may run again
    VOICE_FACE(MOOD_IDLE);
    VOICE_LED(LED_STATE_IDLE);
}

#if SANDY_RADIO
// Closes the radio's socket; what he asked for is the caller's to keep or drop. `why` is
// kept as the radio's close event (sandy_events.h).
static void radio_close(const char *why) {
    char err[96];
    ws_err_take(err, sizeof(err));
    events_add("radio", why, err[0] ? err : NULL);
    health_unwatch();
    ws_close();
    health_watch();
    s_radio_active = false;   // after the close: a late frame still goes to its own buffer
    s_radio_wake_from_ms = 0;   // no radio socket: the wake word opens a call as always
    net_release(NET_OWNER_RADIO);
    if (s_radio_drop_bytes) {
        ESP_LOGW(TAG, "radio dropped %u bytes (its buffer was full)", (unsigned)s_radio_drop_bytes);
        s_radio_drop_bytes = 0;
    }
}

// A dropped socket opens again after 3, 10, then 30 s; after that it stops.
static void radio_retry(const char *why) {
    static const int32_t backoff_ms[] = { 3000, 10000, 30000 };
    if (s_radio_tries >= (int)(sizeof(backoff_ms) / sizeof(backoff_ms[0]))) {
        s_radio_want = false;
        ESP_LOGW(TAG, "radio %s again — stopped after %d tries", why, s_radio_tries);
        events_add("radio", "gave_up", why);
        return;
    }
    s_radio_retry_at = now_ms() + backoff_ms[s_radio_tries];
    ESP_LOGW(TAG, "radio %s — again in %d s", why, (int)(backoff_ms[s_radio_tries] / 1000));
    s_radio_tries++;
}

static void radio_open(void) {
    if (!net_claim(NET_OWNER_RADIO)) {   // an update check holds the network: soon
        s_radio_retry_at = now_ms() + 1000;
        return;
    }
    s_auth_refused = false;
    s_not_paired = false;
    s_server_ended = false;
    s_radio_dropped = false;
    s_radio_end = RADIO_END_NONE;
    s_radio_has_carry = false;
    s_radio_active = true;   // before the socket: its hello says "mode":"radio"
    s_radio_wake_from_ms = INT64_MAX;   // held until auth_ok + RADIO_WAKE_AFTER_MS
    health_unwatch();
    const bool opened = ws_open();
    health_watch();
    if (!opened) {
        s_radio_active = false;
        s_radio_wake_from_ms = 0;
        net_release(NET_OWNER_RADIO);
        events_add("radio", "open_failed", NULL);
        radio_retry("did not open");
        return;
    }
    s_radio_open_ms = now_ms();
    ESP_LOGI(TAG, "radio socket opening");
    events_add("radio", "open", NULL);
}

// From the session manager, each tick: the radio's socket opens when wanted and nothing else
// holds the network, and closes for the wake word, its radio_end, a refusal, or a drop.
static void radio_tick(void) {
    if (!s_radio_stream) return;
    const int64_t t = now_ms();
    if (s_session_active && s_radio_want) s_radio_since_ms = t;   // a call is talk: the cap starts again
    if (s_radio_active) {
        const radio_end_t end = s_radio_end;
        if (s_wake_req) {
            ESP_LOGI(TAG, "wake word: the radio closes for the call");
            radio_close("wake");   // still wanted: it opens again after the call
        } else if (end != RADIO_END_NONE) {
            s_radio_end = RADIO_END_NONE;
            radio_close(end == RADIO_END_RESTART ? "server_restart"
                        : end == RADIO_END_SLEEP ? "sleep_timer"
                                                 : "stopped");
            if (end == RADIO_END_RESTART) {
                s_radio_tries = 0;
                radio_retry("server restarting");
            } else {
                s_radio_want = false;
                if (end == RADIO_END_SLEEP) s_radio_fading = true;
                else s_radio_flush = true;
            }
        } else if (s_auth_refused || s_not_paired || s_server_ended || clock_refused()) {
            ESP_LOGW(TAG, "the server refused the radio");
            radio_close("refused");
            s_radio_want = false;
            s_not_paired = false;
            s_server_ended = false;
            s_radio_flush = true;
        } else if (s_radio_dropped || (!s_authed && t - s_radio_open_ms > RADIO_AUTH_WAIT_MS)) {
            radio_close(s_radio_dropped ? "dropped" : "no_auth");
            radio_retry("dropped");
        } else if (t - s_radio_since_ms > RADIO_MAX_MS) {
            ESP_LOGW(TAG, "radio reached the board's %d min cap", RADIO_MAX_MS / 60000);
            radio_close("cap");
            s_radio_want = false;
            s_radio_fading = true;
        } else if (s_authed && t - s_radio_open_ms > 60000) {
            s_radio_tries = 0;   // a minute of playing: a later drop starts the back-off again
        }
        return;
    }
    if (!s_radio_want || s_session_active || s_wake_req || t < s_radio_retry_at) return;
    if (t - s_radio_since_ms > RADIO_MAX_MS ||
        (s_auth_refused && t - s_auth_refused_at < s_refused_backoff_ms)) {
        s_radio_want = false;
        return;
    }
    if (!identity_complete() || !wifi_sandy_is_connected() || !clock_ok()) {
        s_radio_retry_at = t + 1000;   // not yet: the network or the clock
        return;
    }
    radio_open();
}
#endif

// After session_end: the tone and face the server's reason asked for (server_ended), once.
static void end_cue(void) {
#if ENABLE_BUZZER
    if (s_end_melody != MELODY_NONE) buzzer_play(s_end_melody);
#endif
    if (s_end_mood < MOOD_COUNT) VOICE_FACE(s_end_mood);
    s_end_melody = MELODY_NONE;
    s_end_mood = MOOD_COUNT;
}

// From the session manager: the Wi-Fi status after a few seconds without it.
static void net_tick(void) {
    static int64_t down_since;
    if (wifi_sandy_is_connected()) {
        down_since = 0;
        return;
    }
    if (!down_since) down_since = now_ms();
    // After ~5 s: a normal boot's DHCP takes a couple of seconds.
    if (now_ms() - down_since > 5000) {
        status_set(SANDY_PART_NET, wifi_sandy_password_rejected() ? SANDY_ST_WIFI_BAD_PASS
                                                                  : SANDY_ST_NO_WIFI);
    }
}

// SNTP gets this long before the server's own answer is asked for the time.
#define CLOCK_SNTP_WAIT_MS    15000
// And then once in this long while the clock stays unset (each ask is one TLS handshake).
#define CLOCK_SERVER_RETRY_MS 60000

// The server's HTTPS answer sets the clock through its Date header (clock_http_event) on a
// network that shuts UDP 123, where SNTP never answers. Blocks up to the probe's deadline.
static void clock_from_server(void) {
    static int64_t asked_at;
    if (asked_at && now_ms() - asked_at < CLOCK_SERVER_RETRY_MS) return;
    asked_at = now_ms();
    health_unwatch();
    reach_probe();
    health_watch();
}

// From the session manager: resync after a refusal, and say so when it stays unset.
static void clock_tick(void) {
    static bool resyncing;
    if (clock_refused() && !resyncing && !s_session_active) {
        resyncing = true;
        clock_resync();
    }
    if (!clock_refused()) resyncing = false;
    if (!clock_ok() && !s_session_active && wifi_sandy_is_connected() &&
        (clock_refused() ||
         (clock_started_ms() && now_ms() - clock_started_ms() > CLOCK_SNTP_WAIT_MS))) {
        clock_from_server();
    }
    if (clock_ok()) {
        status_set(SANDY_PART_CLOCK, SANDY_ST_OK);
    } else if (clock_started_ms() && now_ms() - clock_started_ms() > CLOCK_UNSET_SHOW_MS) {
        status_set(SANDY_PART_CLOCK, SANDY_ST_NO_CLOCK);
    }
}

#if ENABLE_SERVO
// The turn toward the caller, kept back until the call is open.
static void neck_turn_tick(void) {
    const int angle = s_turn_to;
    if (angle < 0 || (!s_authed && now_ms() < s_turn_by)) return;
    s_turn_to = -1;
    servo_move_to((uint8_t)angle);
}
#endif

static void voice_task(void *arg) {
    // She listens from boot, network or not: a wake word with no Wi-Fi gets a local
    // answer instead of silence. The network is the session manager's to wait for.
    if (i2s_start() != ESP_OK) {
        ESP_LOGE(TAG, "I2S init failed, voice disabled");
        status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
        vTaskDelete(NULL);
        return;
    }

    // 1 MB PSRAM ≈ 21 s at 24 kHz: Gemini streams faster than realtime (192 KB overflowed).
    // Their bytes in PSRAM, their control blocks here (sandy_psram.h).
    static StaticStreamBuffer_t spk_ctl, tx_ctl, preroll_ctl;
    s_spk_stream = psram_stream_new(1024 * 1024, &spk_ctl);
    s_tx_stream  = psram_stream_new(TX_STREAM_BYTES, &tx_ctl);
    s_preroll = psram_stream_new(PREROLL_BYTES, &preroll_ctl);
    s_ws_mutex = xSemaphoreCreateMutex();
    s_spk_wr_lock = xSemaphoreCreateMutex();
    s_rx_text = heap_caps_malloc(RX_TEXT_MAX, MALLOC_CAP_SPIRAM);
#if SANDY_RADIO
    // Without them there is no radio, and the voice goes on (radio_tick, spk_quiet check).
    static StaticStreamBuffer_t radio_ctl;
    s_radio_stream = psram_stream_new(RADIO_STREAM_BYTES, &radio_ctl);
    s_radio_mix = heap_caps_malloc(SPK_CHUNK_BYTES, MALLOC_CAP_SPIRAM);
    if (!s_radio_stream || !s_radio_mix) {
        ESP_LOGE(TAG, "radio buffers could not be allocated — no radio");
        psram_stream_free(s_radio_stream);
        heap_caps_free(s_radio_mix);
        s_radio_stream = NULL;
        s_radio_mix = NULL;
    }
#endif
    {
        size_t len;
        const uint8_t *pack = clips_pack(&len);
        // Only with a pack: without one there is nothing to say and nothing to hold.
        if (pack) s_say_buf = heap_caps_malloc(SPK_CHUNK_BYTES, MALLOC_CAP_SPIRAM);
        ESP_LOGI(TAG, "status clips: %s (%u bytes)",
                 !pack ? "none in this build" : s_say_buf ? "ready" : "no buffer, silent",
                 (unsigned)len);
    }
    if (!s_spk_stream || !s_tx_stream || !s_ws_mutex || !s_spk_wr_lock || !s_rx_text) {
        ESP_LOGE(TAG, "voice buffers could not be allocated — voice disabled");
        status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
        vTaskDelete(NULL);
        return;
    }

    // The reference the front end cancels against (spk_task writes, mic_task reads).
    s_ref_ring = heap_caps_calloc(REF_RING_SAMPLES, sizeof(int16_t), MALLOC_CAP_SPIRAM);
    static StaticStreamBuffer_t mic_ctl;
    s_mic_q = psram_stream_new(MIC_Q_BYTES, &mic_ctl);
    // BEFORE the audio tasks: they read the front end's handle and chunk size.
    if (!s_ref_ring || !s_mic_q || !afe_init()) {
        ESP_LOGE(TAG, "audio front end unavailable — voice disabled");
        status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
        vTaskDelete(NULL);
        return;
    }


    // Core 1: the amp (highest), the mics and the echo cancelling's feed, about all it has.
    // Core 0: Wi-Fi/TLS, the uplink (6, may wait), the front-end reader, the face. Separate
    // checks so the log says which failed.
    int audio_task_fail = 0;
    if (xTaskCreatePinnedToCore(ws_tx_task, "voice_tx", VOICE_TX_STACK, NULL, 6, NULL, 0) != pdPASS) {
        audio_task_fail++;
        ESP_LOGE(TAG, "audio task voice_tx create FAILED");
    }
    if (xTaskCreatePinnedToCore(spk_task, "voice_spk", 4096, NULL, 9, NULL, 1) != pdPASS) {
        audio_task_fail++;
        ESP_LOGE(TAG, "audio task voice_spk create FAILED");
    }
    if (xTaskCreatePinnedToCore(mic_task, "voice_mic", 4096, NULL, 8, NULL, 1) != pdPASS) {
        audio_task_fail++;
        ESP_LOGE(TAG, "audio task voice_mic create FAILED");
    }
    // The echo cancelling runs inside feed(): about two thirds of a core. Core 1, where the
    // front end's reader is not, and below the face (5) and the uplink (6): it takes what they
    // leave, the half-second queue covers its slow moments, and they never starve behind it.
    if (xTaskCreatePinnedToCore(feed_task, "voice_feed", 5120, NULL, 4, NULL, 1) != pdPASS) {
        audio_task_fail++;
        ESP_LOGE(TAG, "audio task voice_feed create FAILED");
    }
    // The front end's own worker runs on core 1; reading it can wait on core 0.
    if (xTaskCreatePinnedToCore(proc_task, "voice_proc", 6144, NULL, 8, NULL, 0) != pdPASS) {
        audio_task_fail++;
        ESP_LOGE(TAG, "audio task voice_proc create FAILED");
    }
    // She can hear now: booting is over (each part reports its own faults).
    status_set(SANDY_PART_SYSTEM, SANDY_ST_OK);
    if (audio_task_fail) {
        // Out of internal RAM for stacks: say so on her face.
        ESP_LOGE(TAG, "%d of 5 audio tasks did not start (heap_int free=%u largest=%u)",
                 audio_task_fail,
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
        status_set(SANDY_PART_VOICE, SANDY_ST_LOW_MEMORY);
    }

    if (!s_wake_ready) {
        // Fail closed: without a wake word the mic stays local (no always-on streaming).
        // Command words still open a session if loaded.
        ESP_LOGE(TAG, "wake word unavailable — the microphone stays local "
                      "(sessions open only from a command word)");
    }

    // Session manager: the paid link is up only between a wake word and the silence after.
    health_watch();
    for (;;) {
        health_feed();
        net_tick();
        clock_tick();
#if ENABLE_SERVO
        neck_turn_tick();
#endif
#if SANDY_RADIO
        radio_tick();
        if (s_radio_active) {   // its own socket: none of the call's branches below are its
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }
#endif
        if (s_session_active && s_tx_send_since && now_ms() - s_tx_send_since > TX_STUCK_MS) {
            // An uplink write hung (unwatched, see tx_send_begin): the link is barely moving.
            // Stop the client so the write gives up (its socket times out, the lock it then
            // waits for is freed when the client's task stops), end the call, and dial again:
            // the conversation lives on the server, so the next call carries on with it.
            ESP_LOGW(TAG, "uplink send stuck for %d s — hanging up",
                     (int)((now_ms() - s_tx_send_since) / 1000));
            status_set(SANDY_PART_LINK, SANDY_ST_LINK_STALL);
            esp_websocket_client_handle_t c = s_client;   // stable: ws_tx_task holds the lock
            health_unwatch();
            if (c) esp_websocket_client_stop(c);
            health_watch();
            session_heap_report();
            session_end("stuck");
            // Once in two minutes at most: on a link that stays this bad, every call would hang
            // the same way, and each one opens a paid model session.
            static int64_t s_redialed_at;
            if (!s_redialed_at || now_ms() - s_redialed_at > 120000) {
                s_redialed_at = now_ms();
                s_wake_req = true;
            }
        }
        if (s_session_active && (s_auth_refused || clock_refused() || s_not_paired || s_server_ended)) {
            // Refused or ended by the server: end now (a clock refusal resyncs; see clock_tick).
            ESP_LOGW(TAG, "closing the session the server refused or ended");
            session_heap_report();
            session_end(s_auth_refused || s_not_paired ? "refused"
                        : clock_refused()             ? "clock_refused"
                                                      : "server_ended");
            // Not faults to back off from: the next wake word asks again, so a pairing in the
            // app takes effect at once.
            s_server_ended = false;
            s_not_paired = false;
            end_cue();
        } else if (s_session_active && s_server_closed) {
            s_server_closed = false;
            session_heap_report();
            session_end("server_closed");
        } else if (!s_session_active && s_wake_req && !identity_complete()) {
            // No server to call and no name to call it with: say so, not "no internet".
            s_wake_req = false;
            ESP_LOGW(TAG, "wake word, but this board is not set up");
            events_add("call", "not_opened", "not_set_up");
            status_set(SANDY_PART_IDENTITY, SANDY_ST_NOT_SET_UP);
#if ENABLE_BUZZER
            buzzer_play(MELODY_ERROR);
#endif
            VOICE_FACE(MOOD_CONFUSED);
            VOICE_LED(LED_STATE_IDLE);
        } else if (!s_session_active && s_wake_req && !wifi_sandy_is_connected()) {
            // Heard, but nowhere to send it: answer here, with a tone and a face.
            s_wake_req = false;
            ESP_LOGW(TAG, "wake word with no Wi-Fi");
            events_add("call", "not_opened", "no_wifi");
            status_set(SANDY_PART_NET, wifi_sandy_password_rejected() ? SANDY_ST_WIFI_BAD_PASS
                                                                      : SANDY_ST_NO_WIFI);
#if ENABLE_BUZZER
            buzzer_play(MELODY_SAD);
#endif
            VOICE_FACE(MOOD_WORRIED);
            VOICE_LED(LED_STATE_IDLE);
        } else if (!s_session_active && s_wake_req && !clock_ok()) {
            // The hello would be refused: say so here instead of opening a doomed call.
            s_wake_req = false;
            ESP_LOGW(TAG, "wake ignored: the clock is not set yet");
            events_add("call", "not_opened", "no_clock");
            status_set(SANDY_PART_CLOCK, SANDY_ST_NO_CLOCK);
#if ENABLE_BUZZER
            buzzer_play(MELODY_ERROR);
#endif
            VOICE_FACE(MOOD_CONFUSED);
            VOICE_LED(LED_STATE_IDLE);
        } else if (!s_session_active) {
            if (s_wake_req && s_auth_refused &&
                now_ms() - s_auth_refused_at < s_refused_backoff_ms) {
                s_wake_req = false;
                ESP_LOGW(TAG, "wake ignored: the server refused this device %d s ago",
                         (int)((now_ms() - s_auth_refused_at) / 1000));
                events_add("call", "not_opened", "refused_lately");
                status_set(s_refused_part, s_refused_status);
#if ENABLE_BUZZER
                buzzer_play(MELODY_ERROR);
#endif
                VOICE_FACE(MOOD_CONFUSED);
                VOICE_LED(LED_STATE_IDLE);
            } else if (s_wake_req && now_ms() < s_wake_tone_until) {
                // The radio starts once the tone is over. The wake stays pending, so what he
                // says meanwhile is kept (proc_task's preroll).
            } else if (s_wake_req) {
                s_wake_req = false;
                // The back-off is over: this call is a fresh try, and only a refusal of it
                // may end it. Left latched, the session manager closed every call a tick
                // after it opened, and her voice was gone until the power was cut.
                s_auth_refused = false;
                s_server_closed = false;   // a close of the call before belongs to it
                s_server_ended = false;
                s_end_melody = MELODY_NONE;
                s_end_mood = MOOD_COUNT;
                s_working_since = 0;
                s_call_authed = false;
                // One TLS session at a time (sandy_net_busy.h): wait out a short manifest fetch,
                // else drop the wake. Held until ws_close.
                for (int i = 0; i < 50 && !net_claim(NET_OWNER_VOICE); i++) {
                    vTaskDelay(pdMS_TO_TICKS(100));
                    health_feed();
                }
                if (net_owner() != NET_OWNER_VOICE) {
                    ESP_LOGW(TAG, "wake ignored: update in progress");
                    events_add("call", "not_opened", "updating");
                    VOICE_FACE(MOOD_IDLE);
                    VOICE_LED(LED_STATE_IDLE);
                    continue;
                }
                ESP_LOGI(TAG, "opening voice session");
                s_tx_open_until = 0;
                s_ref_realign = true;   // she is quiet now: re-measure the echo reference
                // Waits for the uplink's socket lock (one send: on a dripping link, tens of seconds).
                health_unwatch();
                const bool opened = ws_open();
                health_watch();
                if (opened) {
                    s_session_voice_ms = now_ms();
                    s_session_open_ms = now_ms();
                    call_play_start();
                    s_link_lost_ms = 0;
                    s_session_active = true;
#if SANDY_RADIO
                    s_call_over_radio = s_radio_want;   // its quiet end goes back to the radio
#endif
                    // The cushion is the last call's: starting each call at the smallest one
                    // made her first reply stop and start again until it had grown.
                    s_calm_replies = 0;
                    s_played_ms = 0;
                    VOICE_SESSION(true);
                    events_add("call", "open", NULL);
                } else {
                    // A failed open must clear the wake face and say why, or she stares, deaf.
                    unsigned largest = heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL);
                    ESP_LOGE(TAG, "ws open failed (int free=%u largest=%u)",
                             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                             largest);
                    const char *failed;
                    if (!wifi_sandy_is_connected()) {
                        failed = "no_wifi";
                        status_set(SANDY_PART_NET, SANDY_ST_NO_WIFI);
                    } else if (largest < WS_TASK_MIN_BLOCK) {
                        // Not enough contiguous internal RAM for TLS.
                        failed = "low_memory";
                        status_set(SANDY_PART_LINK, SANDY_ST_LOW_MEMORY);
                    } else {
                        failed = "no_server";
                        status_set(SANDY_PART_LINK, SANDY_ST_NO_SERVER);
                    }
                    events_add("call", "open_failed", failed);
                    net_release(NET_OWNER_VOICE);   // ws_open left no socket behind
                }
            }
        } else if (s_link_lost_ms && !s_authed) {
            // Link down mid-call: hold the session within the grace window while the client re-auths.
            if ((now_ms() - s_link_lost_ms) < VOICE_RECONNECT_GRACE_MS) {
                s_session_voice_ms = now_ms();
            } else {
                ESP_LOGW(TAG, "link did not come back in %dms, ending session",
                         VOICE_RECONNECT_GRACE_MS);
                // Now, not on the next tick: the client's next failed reconnect lands first,
                // sets the link lost again and starts a second grace.
                session_heap_report();
                session_end("link_lost");
            }
        } else if (s_rx.mode == CALL_LISTEN) {
            // Listening: the server keeps the clocks (two hours, ten quiet minutes). These are
            // wider, for a server that died silently, so the mic is never left open for ever.
            const int64_t t = now_ms();
            if (t - s_rx.listen_since > VOICE_LISTEN_MAX_MS) {
                ESP_LOGW(TAG, "listening passed its %d min cap, closing", VOICE_LISTEN_MAX_MS / 60000);
                session_heap_report();
                session_end("listen_cap");
            } else if (t - s_session_voice_ms > VOICE_LISTEN_IDLE_MS) {
                ESP_LOGW(TAG, "listening with nobody talking for %d min, closing",
                         VOICE_LISTEN_IDLE_MS / 60000);
                session_heap_report();
                session_end("listen_idle");
            } else if (t - max_ms(s_last_rx_any_ms, s_rx.listen_since) > VOICE_LISTEN_DEAD_MS) {
                ESP_LOGW(TAG, "nothing from the server for %d s while listening, closing",
                         VOICE_LISTEN_DEAD_MS / 1000);
                session_heap_report();
                session_end("listen_dead");
            }
        } else if (!s_playing && now_ms() - s_session_open_ms > VOICE_SESSION_MAX_MS) {
            ESP_LOGW(TAG, "session reached its %d min cap, closing", VOICE_SESSION_MAX_MS / 60000);
            session_heap_report();
            session_end("cap");
        } else if (!s_playing &&
                   now_ms() - max_ms(s_last_rx_audio_ms, s_session_open_ms) > VOICE_NO_REPLY_MS) {
            // Speech keeps a session open, but not talk she never answers.
            ESP_LOGW(TAG, "%d s of talk with no reply from her, closing", VOICE_NO_REPLY_MS / 1000);
            session_heap_report();
            session_end("no_reply");
        } else if ((now_ms() - s_session_voice_ms) > CALL_IDLE_MS() && !s_playing) {
            ESP_LOGI(TAG, "session idle, closing");
            session_heap_report();
            session_end("idle");
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}

esp_err_t voice_init(void) {
    // 12 KB: aec_create_from_config goes deep.
    xTaskCreate(voice_task, "voice", 12288, NULL, 5, NULL);
    return ESP_OK;
}

#if ENABLE_ECHO_PROBE
void voice_dev_wake(void) {
    if (!s_session_active) s_wake_req = true;
}
#endif

#if SANDY_RADIO
void voice_radio_open(void) {
    s_radio_since_ms = now_ms();
    s_radio_tries = 0;
    s_radio_retry_at = 0;
    s_radio_want = true;   // the session manager opens it, after a call if one is on
    ESP_LOGI(TAG, "radio asked for");
}
#endif

void voice_hold_for_update(bool hold) {
    s_update_hold = hold;
    ESP_LOGW(TAG, "echo cancelling %s for an update", hold ? "paused" : "back on");
}

int voice_output_level(void) {
    return s_playing ? s_out_level : 0;
}

bool voice_is_connected(void) {
    return s_authed;
}

bool voice_session_is_active(void) {
    return s_session_active;
}

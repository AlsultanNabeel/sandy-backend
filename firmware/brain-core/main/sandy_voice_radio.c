// The radio's socket, buffer and volume: opened and closed from the session manager (radio_tick),
// filled by the socket's task (radio_rx), read by spk_task (radio_chunk).

#include "sandy_voice.h"
#include "sandy_voice_priv.h"
#include "sandy_clock.h"
#include "sandy_events.h"
#include "sandy_health.h"
#include "sandy_identity.h"
#include "sandy_net_busy.h"
#include "sandy_wifi.h"

#include <string.h>

#include "esp_log.h"

static const char *TAG = "voice";

#if SANDY_RADIO
// ── The radio (phase six, ARCHITECTURE_MAP §2.4f) ──
// Its own socket, "mode":"radio" in the hello, never open beside a call (one TLS session,
// sandy_net_busy.h): the wake word ducks it and closes it, the call runs as always, and when the
// call ends it opens again if still wanted. The server decodes the station and sends the call's
// own PCM, which plays from its own buffer under her voice.
typedef enum { RADIO_END_NONE = 0, RADIO_END_STOP, RADIO_END_SLEEP, RADIO_END_RESTART } radio_end_t;
StreamBufferHandle_t s_radio_stream;   // the station, waiting to play (PSRAM)
int16_t *s_radio_mix;                  // spk_task's: one chunk of it (PSRAM)
volatile bool s_radio_want;            // asked for: the server's "open", or the call's frame
volatile bool s_radio_active;          // the socket open now is the radio's
volatile bool s_radio_dropped;         // that socket closed with no radio_end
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

// The wake word counts over the radio from this moment (RADIO_WAKE_AFTER_MS): INT64_MAX while
// its socket connects, auth_ok + the hold once it is up, 0 with no radio socket.
_Atomic int64_t s_radio_wake_from_ms;
// A wake word over the playing radio, waiting for his words (RADIO_WAKE_CONFIRM_MS): when it
// came, else 0. The radio is silent meanwhile, its socket still open.
_Atomic int64_t s_radio_confirm_at;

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
void on_radio_frame(const char *msg, int len) {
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
void on_radio_end(const char *msg, int len) {
    char why[16];
    if (!json_str_field(msg, len, "why", why, sizeof(why))) why[0] = '\0';
    s_radio_end = !strcmp(why, "restart") ? RADIO_END_RESTART
                : !strcmp(why, "sleep")   ? RADIO_END_SLEEP : RADIO_END_STOP;
    ESP_LOGI(TAG, "the server ended the radio (%s)", why[0] ? why : "no reason");
}

// The station's PCM, into its own buffer: its half samples paired like hers (on_ws_event).
void radio_rx(const uint8_t *p, size_t len) {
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

static int  s_radio_level = 100;   // spk_task's: its duck now, moving toward the target
static bool s_radio_cushioned;     // spk_task's: playing (else filling to RADIO_PREBUF_BYTES)

// The radio's next `ns` samples into `out`, at its gain and its duck: RADIO_DUCK_PCT from the
// wake word to the call's end, faded out at a sleep timer's end. False: nothing to play.
// Never touches s_playing, s_played_ms or s_out_level: her face, her mouth and her barge-in
// stay hers. Into the echo reference like every sample the amp plays (spk_write).
bool radio_chunk(int16_t *out, int ns) {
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
void radio_tick(void) {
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

void voice_radio_open(void) {
    s_radio_since_ms = now_ms();
    s_radio_tries = 0;
    s_radio_retry_at = 0;
    s_radio_want = true;   // the session manager opens it, after a call if one is on
    ESP_LOGI(TAG, "radio asked for");
}
#endif

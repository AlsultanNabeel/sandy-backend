// The server's control frames, read by "type": what each one changes in the call, and what she
// does about each error code.

#include "sandy_voice.h"
#include "sandy_voice_priv.h"
#include "sandy_clock.h"
#include "sandy_reach.h"

#include <string.h>

#include "esp_log.h"
#include "mbedtls/platform_util.h"   // zeroize key bytes

#if ENABLE_BUZZER
#include "sandy_buzzer.h"
#endif

static const char *TAG = "voice";

// What the server's frames leave behind: her open reply, the mute after a barge-in, a cut
// frame's half sample, the call's mode (sandy_rx_rules.h).
rx_state_t s_rx;

// Server refused this device (key or clock). Holds wake words off until the back-off
// passes, instead of retrying every five seconds; the next call clears it. A refused key
// waits 10 min; `rekey_needed` only a minute, since the owner re-keying in the app opens a
// 15 min window the next wake word must land in.
volatile bool    s_auth_refused;
_Atomic int64_t s_auth_refused_at;
volatile int32_t s_refused_backoff_ms;
#define VOICE_AUTH_BACKOFF_MS  (10 * 60 * 1000)
#define VOICE_REKEY_BACKOFF_MS (60 * 1000)

volatile bool s_not_paired;   // the server opens no call: no account paired this board
// The server ended or refused this call for a reason of its own (its fault, the day's minutes,
// another call, its time limit): hang up now, with no back-off; the next wake word asks again.
volatile bool s_server_ended;
// What she does once that call is down: a tone and a face (MELODY_NONE / MOOD_COUNT: nothing).
volatile sandy_melody_t s_end_melody = MELODY_NONE;
volatile sandy_mood_t s_end_mood = MOOD_COUNT;

// The server repeats {"type":"working"} while a tool runs (a search, a picture): each one keeps
// the call open, up to VOICE_WORKING_MAX_MS from the first, so a slow tool's answer is heard.
_Atomic int64_t s_working_since;   // 0: no tool running
_Atomic int64_t s_last_rx_any_ms;  // any frame from the server (its ping every 20 s)

// This call got an auth_ok: a drop after it is the link, before it the server was never reached.
volatile bool s_call_authed;

// قيمة نصّية من إطار تحكّم، بالإيد بلا محلّل JSON.
// بتقرا الإطار كله: مفتاح الوسيط بيجي بآخر المصافحة.
bool json_str_field(const char *data, int len, const char *key,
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
volatile sandy_part_t   s_refused_part = SANDY_PART_LINK;
volatile sandy_status_t s_refused_status = SANDY_ST_AUTH_FAILED;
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
void on_ws_text(const char *msg, int len) {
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

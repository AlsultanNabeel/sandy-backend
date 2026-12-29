// What the server asks of her, by channel (the contract: ARCHITECTURE_MAP §4.5).

#include "sandy_commands.h"
#include "sandy_types.h"
#include "sandy_servo.h"
#include "sandy_buzzer.h"
#include "sandy_motors.h"
#include "sandy_face.h"
#include "sandy_ota.h"
#include "sandy_range.h"
#include "sandy_led.h"
#include "sandy_screen.h"
#include "mbedtls/base64.h"
#include "mbedtls/platform_util.h"
#include "esp_heap_caps.h"
#include "sandy_audio_ctl.h"
#include "sandy_wifi.h"
#include "sandy_ir.h"
#include "sandy_voice.h"
#include "config.h"
#include "sandy_identity.h"
#include "cJSON.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include <ctype.h>
#include <string.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/time.h>
#include "sandy_health.h"

static const char *TAG = "commands";

// ─── Channel handlers ───

// A whole number and nothing else, within [lo, hi]. atoi turned "", "abc" or "5x" into
// 0 or 5: an empty volume muted her and an empty angle swung the neck to its end.
static bool parse_int(const char *s, int lo, int hi, int *out) {
    if (!s || !*s) return false;
    const char *p = s;
    if (*p == '-') p++;
    if (!*p) return false;
    long v = 0;
    for (; *p; p++) {
        if (*p < '0' || *p > '9') return false;
        v = v * 10 + (*p - '0');
        if (v > 1000000) return false;   // far past any range here
    }
    if (*s == '-') v = -v;
    if (v < lo || v > hi) return false;
    *out = (int)v;
    return true;
}

// The number after `"key":` in a small JSON payload, by the same rule.
static bool json_int(const char *json, const char *key, int lo, int hi, int *out) {
    const char *p = strstr(json, key);
    if (!p) return false;
    p += strlen(key);
    while (*p == ' ') p++;
    char num[12];
    size_t n = 0;
    while ((p[n] == '-' || (p[n] >= '0' && p[n] <= '9')) && n < sizeof(num) - 1) {
        num[n] = p[n];
        n++;
    }
    num[n] = '\0';
    return parse_int(num, lo, hi, out);
}

// "<name>:<ms>" from the server (face_events.py): a face for a while with no sound, then
// back to idle. Never over a call (her face is her words there); safe mode never gets here.
#define MOOD_HOLD_MAX_MS (2 * 60 * 1000)
static esp_timer_handle_t s_mood_timer;

static void _mood_hold_over(void *arg) {
    (void)arg;
    if (!voice_session_is_active()) face_set_mood(MOOD_IDLE);
}

static void _handle_mood_hold(const char *name, const char *ms_text) {
    sandy_mood_t mood;
    int ms;
    if (!face_mood_by_name(name, &mood) || !parse_int(ms_text, 1, MOOD_HOLD_MAX_MS, &ms)) {
        ESP_LOGW(TAG, "mood hold refused: %.24s", name);
        return;
    }
    if (voice_session_is_active()) return;
    if (!s_mood_timer) {
        const esp_timer_create_args_t a = { .callback = _mood_hold_over, .name = "mood_hold" };
        if (esp_timer_create(&a, &s_mood_timer) != ESP_OK) return;
    }
    esp_timer_stop(s_mood_timer);
    face_set_mood_from_app(mood);
    esp_timer_start_once(s_mood_timer, (uint64_t)ms * 1000);
}

static void _handle_mood(const char *val) {
    const char *colon = strchr(val, ':');
    if (colon) {
        char name[24];
        size_t n = (size_t)(colon - val);
        if (n == 0 || n >= sizeof(name)) { ESP_LOGW(TAG, "unknown mood: %.24s", val); return; }
        memcpy(name, val, n);
        name[n] = '\0';
        _handle_mood_hold(name, colon + 1);
        return;
    }
    sandy_mood_t mood;
    if (face_mood_by_name(val, &mood)) {
        // The app's face stays: a hold running out never takes it back to idle.
        if (s_mood_timer) esp_timer_stop(s_mood_timer);
        face_set_mood_from_app(mood);   // also sets g_current_mood
        return;
    }
    ESP_LOGW(TAG, "unknown mood: %s", val);
}

static void _handle_servo(const char *val) {
    int angle;
    if (!parse_int(val, 0, 180, &angle)) { ESP_LOGW(TAG, "servo: not an angle: %.16s", val); return; }
    servo_move_to((uint8_t)angle);
}

// حركة = الجسم كله: رقبة + وش + نغمة + إضاءة.
// `MOOD_COUNT` / `MELODY_COUNT` / `LED_FX_COUNT` معناها «لا تغيّر هالجزء».
typedef struct {
    const char      *name;
    sandy_gesture_t  g;
    sandy_mood_t     mood;
    sandy_melody_t   melody;
    sandy_led_fx_t   fx;
} gesture_scene_t;

static const gesture_scene_t GESTURE_MAP[] = {
    // الاسم        الحركة               الوش              النغمة              الإضاءة
    {"nod",        GESTURE_NOD,        MOOD_HAPPY,       MELODY_YES,        LED_FX_COUNT},
    {"shake",      GESTURE_SHAKE,      MOOD_CONFUSED,    MELODY_NO,         LED_FX_COUNT},
    {"tilt",       GESTURE_TILT,       MOOD_CURIOUS,     MELODY_CURIOUS,    LED_FX_COUNT},
    {"scan",       GESTURE_SCAN,       MOOD_ALERT,       MELODY_COUNT,      LED_FX_PULSE},
    {"dance",      GESTURE_DANCE,      MOOD_PLAYFUL,     MELODY_CELEBRATE,  LED_FX_PARTY},
    {"wake",       GESTURE_WAKE,       MOOD_HAPPY,       MELODY_HELLO,      LED_FX_SUNRISE},
    {"sleep",      GESTURE_SLEEP,      MOOD_SLEEPY,      MELODY_BYE,        LED_FX_BREATHE},
    {"look_left",  GESTURE_LOOK_LEFT,  MOOD_COUNT,       MELODY_COUNT,      LED_FX_COUNT},
    {"look_right", GESTURE_LOOK_RIGHT, MOOD_COUNT,       MELODY_COUNT,      LED_FX_COUNT},
    {"center",     GESTURE_CENTER,     MOOD_IDLE,        MELODY_COUNT,      LED_FX_COUNT},
};

static void _handle_gesture(const char *val) {
    for (size_t i = 0; i < sizeof(GESTURE_MAP)/sizeof(GESTURE_MAP[0]); i++) {
        const gesture_scene_t *s = &GESTURE_MAP[i];
        if (strcmp(val, s->name)) continue;

        if (s->mood < MOOD_COUNT) face_set_mood(s->mood);   // sets g_current_mood too
        if (s->melody < MELODY_COUNT) buzzer_play(s->melody);
        // `led_set_effect` بترجّع false وقت الجلسة الحيّة، فمؤشّر الخصوصية بيغلب.
        // Keep the current colour at mid speed (0 meant black).
        if (s->fx < LED_FX_COUNT) led_set_effect(s->fx, LED_RGB_KEEP, 5);

        servo_gesture(s->g);
        return;
    }
    ESP_LOGW(TAG, "unknown gesture: %s", val);
}

static void _handle_buzzer(const char *val) {
    if      (!strcmp(val, "boot"))    buzzer_play(MELODY_BOOT);
    else if (!strcmp(val, "happy"))   buzzer_play(MELODY_HAPPY);
    else if (!strcmp(val, "curious")) buzzer_play(MELODY_CURIOUS);
    else if (!strcmp(val, "sad"))     buzzer_play(MELODY_SAD);
    else if (!strcmp(val, "alert"))   buzzer_play(MELODY_ALERT);
    else if (!strcmp(val, "error"))   buzzer_play(MELODY_ERROR);
    else if (!strcmp(val, "focus_start")) buzzer_play(MELODY_FOCUS_START);
    else if (!strcmp(val, "focus_break")) buzzer_play(MELODY_FOCUS_BREAK);
    else if (!strcmp(val, "focus_end"))   buzzer_play(MELODY_FOCUS_END);
    else if (!strcmp(val, "hello"))       buzzer_play(MELODY_HELLO);
    else if (!strcmp(val, "bye"))         buzzer_play(MELODY_BYE);
    else if (!strcmp(val, "yes"))         buzzer_play(MELODY_YES);
    else if (!strcmp(val, "no"))          buzzer_play(MELODY_NO);
    else if (!strcmp(val, "thinking"))    buzzer_play(MELODY_THINKING);
    else if (!strcmp(val, "celebrate"))   buzzer_play(MELODY_CELEBRATE);
    else if (!strcmp(val, "notify"))      buzzer_play(MELODY_NOTIFY);
    else if (!strcmp(val, "lowbatt"))     buzzer_play(MELODY_LOWBATT);
    else ESP_LOGW(TAG, "unknown melody: %s", val);
}

// Focus state (compact JSON from focus_store._focus_payload); hand-parsed. The round counts
// are newer: an older server sends none, and then no dots are drawn.
static void _handle_focus(const char *val) {
    int phase = 0;   // 0 off, 1 focus, 2 break
    if      (strstr(val, "\"phase\":\"focus\"")) phase = 1;
    else if (strstr(val, "\"phase\":\"break\"")) phase = 2;
    int remaining = 0, total = 0;
    // A focus with broken numbers is refused; "off" needs none.
    if (phase != 0 &&
        (!json_int(val, "\"remaining_sec\":", 0, 24 * 3600, &remaining) ||
         !json_int(val, "\"total_sec\":", 0, 24 * 3600, &total))) {
        ESP_LOGW(TAG, "focus: bad numbers: %.60s", val);
        return;
    }
    int rounds = 0, done = 0;
    if (!json_int(val, "\"rounds\":", 0, 99, &rounds)) rounds = 0;
    if (!json_int(val, "\"rounds_done\":", 0, 99, &done)) done = 0;
    // What he is focusing on may hold any letter, quote or escape: a real parser for it.
    cJSON *root = phase != 0 ? cJSON_Parse(val) : NULL;
    const cJSON *l = root ? cJSON_GetObjectItemCaseSensitive(root, "label") : NULL;
    face_set_focus_label(cJSON_IsString(l) && l->valuestring ? l->valuestring : "");
    cJSON_Delete(root);
    face_set_focus(phase, remaining, total, rounds, done);
}

// What she is busy with (features/robot_busy): {"lines":["...", ...]}, at most FACE_BUSY_LINES
// strings shown, anything else in the list passed over; [] takes the pill away. Broken JSON
// leaves what is shown as it is.
static void _handle_busy(const char *val) {
#if ENABLE_FACE
    cJSON *root = cJSON_Parse(val);
    const cJSON *list = root ? cJSON_GetObjectItemCaseSensitive(root, "lines") : NULL;
    if (!cJSON_IsArray(list)) {
        ESP_LOGW(TAG, "busy: bad payload: %.60s", val);
        cJSON_Delete(root);
        return;
    }
    const char *lines[FACE_BUSY_LINES];
    int n = 0;
    const cJSON *item;
    cJSON_ArrayForEach(item, list) {
        if (n >= FACE_BUSY_LINES) break;
        if (cJSON_IsString(item) && item->valuestring && item->valuestring[0]) {
            lines[n++] = item->valuestring;
        }
    }
    face_set_busy(lines, n);   // copied in there, before the JSON goes
    cJSON_Delete(root);
#else
    (void)val;
#endif
}

// `{"move":"...","line":"...","ms":N,"talk":true}` (features/idle_life): one small move or a
// scene for her face; `talk` when her answer in a chat or a call sent it.
static void _handle_idle(const char *val) {
#if ENABLE_FACE
    cJSON *root = cJSON_Parse(val);
    const cJSON *move = root ? cJSON_GetObjectItemCaseSensitive(root, "move") : NULL;
    const cJSON *line = root ? cJSON_GetObjectItemCaseSensitive(root, "line") : NULL;
    const cJSON *ms = root ? cJSON_GetObjectItemCaseSensitive(root, "ms") : NULL;
    const cJSON *talk = root ? cJSON_GetObjectItemCaseSensitive(root, "talk") : NULL;
    if (!cJSON_IsString(move)) {
        ESP_LOGW(TAG, "idle: bad payload: %.60s", val);
        cJSON_Delete(root);
        return;
    }
    face_idle_beat(move->valuestring, cJSON_IsString(line) ? line->valuestring : "",
                   cJSON_IsNumber(ms) ? ms->valueint : 0,
                   cJSON_IsTrue(talk));   // copied in there, before the JSON goes
    // What she plays by herself until the next beat, from a server that sends it.
    const cJSON *fill = cJSON_GetObjectItemCaseSensitive(root, "fill");
    const cJSON *gap = cJSON_GetObjectItemCaseSensitive(root, "gap");
    const cJSON *hold = cJSON_GetObjectItemCaseSensitive(root, "for");
    if (cJSON_IsString(fill)) {
        face_idle_fill(fill->valuestring, cJSON_IsNumber(gap) ? gap->valueint : 0,
                       cJSON_IsNumber(hold) ? hold->valueint : 0);
    }
    const cJSON *wall = cJSON_GetObjectItemCaseSensitive(root, "wall");
    if (cJSON_IsString(wall)) face_set_wall(wall->valuestring);
    cJSON_Delete(root);
#else
    (void)val;
#endif
}

static void _handle_base(const char *val) {
    if      (!strcmp(val, "forward"))  motors_command(MOTOR_FORWARD,  0);
    else if (!strcmp(val, "backward")) motors_command(MOTOR_BACKWARD, 0);
    else if (!strcmp(val, "left"))     motors_command(MOTOR_LEFT,     0);
    else if (!strcmp(val, "right"))    motors_command(MOTOR_RIGHT,    0);
    else if (!strcmp(val, "stop"))     motors_stop();
    else ESP_LOGW(TAG, "unknown base cmd: %s", val);
}

// ─── Audio handlers ───
// Plain payloads ("on", "off", a number), validated by the backend's device_store.command_payload.

static void _handle_mic_gain(sandy_mic_ch_t ch, const char *val) {
    int g;
    if (!parse_int(val, AUDIO_GAIN_MIN, AUDIO_GAIN_MAX, &g)) {
        ESP_LOGW(TAG, "mic gain: not a number in range: %.16s", val);
        return;
    }
    mic_set_gain(ch, g);
}

static void _handle_mic_mute(sandy_mic_ch_t ch, const char *val) {
    // "on" = mic on, so muted is the opposite.
    bool on = !strcmp(val, "on");
    mic_set_muted(ch, !on);
}

static void _handle_volume(const char *val) {
    int v;
    if (!parse_int(val, 0, 100, &v)) { ESP_LOGW(TAG, "volume: not 0..100: %.16s", val); return; }
    spk_set_volume(v);
}

static void _handle_speaker_test(const char *val) {
    if      (!strcmp(val, "beep"))  spk_play(SPK_BEEP);
    else if (!strcmp(val, "chime")) spk_play(SPK_CHIME);
    else if (!strcmp(val, "alert")) spk_play(SPK_ALERT);
    else if (!strcmp(val, "sweep")) spk_play(SPK_SWEEP);
    else if (!strcmp(val, "soft"))  spk_play(SPK_SOFT);
    else if (!strcmp(val, "happy")) spk_play(SPK_HAPPY);
    else spk_play(SPK_BEEP);   // مجهول = الفحص العادي، مش صمت محيّر
}

// State names drive the privacy indicator (always wins); anything else is an
// effect, optionally "name:rrggbb:speed". See sandy_led.h.
static void _handle_led(const char *val) {
    if      (!strcmp(val, "idle"))      { led_set_state(LED_STATE_IDLE);      return; }
    else if (!strcmp(val, "listening")) { led_set_state(LED_STATE_LISTENING); return; }
    else if (!strcmp(val, "talking"))   { led_set_state(LED_STATE_TALKING);   return; }

    char name[16] = {0};
    uint32_t rgb = LED_RGB_KEEP;   // no colour keeps the current one
    int speed = 5;

    const char *c1 = strchr(val, ':');
    size_t nlen = c1 ? (size_t)(c1 - val) : strlen(val);
    if (nlen >= sizeof(name)) nlen = sizeof(name) - 1;
    memcpy(name, val, nlen);

    if (c1) {
        // Exactly six hex digits, or leave the colour alone.
        char *end = NULL;
        uint32_t v = (uint32_t)strtoul(c1 + 1, &end, 16);
        if (end == c1 + 7 && (*end == ':' || *end == '\0')) rgb = v;
        const char *c2 = strchr(c1 + 1, ':');
        if (c2 && !parse_int(c2 + 1, 1, 10, &speed)) {
            ESP_LOGW(TAG, "led: speed is not 1..10: %.16s", c2 + 1);
            return;
        }
    }

    sandy_led_fx_t fx = led_fx_from_name(name);
    if (fx == LED_FX_COUNT) { ESP_LOGW(TAG, "unknown led value: %s", val); return; }
    // "off" hands the light back to the indicator.
    if (fx == LED_FX_OFF) { led_set_state(LED_STATE_OFF); return; }
    led_set_effect(fx, rgb, speed);
}

// ── The display ──
// "text:..." shows a line, "card:<json>" a card (screen_show_card), "note:<json>" a reminder
// under her small face (screen_show_note), "dismiss" clears it.
static void _handle_screen(const char *val) {
#if ENABLE_FACE
    if (!strncmp(val, "text:", 5))     { screen_show_text(val + 5); return; }
    if (!strncmp(val, "card:", 5))     { screen_show_card(val + 5); return; }
    if (!strncmp(val, "note:", 5))     { screen_show_note(val + 5); return; }
    if (!strcmp(val, "dismiss"))       { screen_dismiss();          return; }
    if (!strcmp(val, "clear"))         { screen_dismiss();          return; }
    ESP_LOGW(TAG, "unknown screen command: %.24s", val);
#else
    (void)val;
#endif
}

// تغيير الشبكة، موقّع زي المسح (node_store.signing_keys، wifi_switch._signed_command):
//   "wifi:<ms>:<اسم بالسداسي>:<كلمة السر مختومة بالسداسي>:<hmac>"
// التوقيع HMAC-SHA256 ع "wifi|<عقدة>|<ms>|<اسم>|<مختومة>" بمفتاح اللوح (المشترك لما ما عنده)،
// وكلمة السر (٦٤ بايت محشية أصفار) XOR مع HMAC ع "wifi-pass|<عقدة>|<ms>|0" و"…|1".
// مرفوض بلا توقيع، بساعة مش مضبوطة، أبعد من دقيقتين، أو مش أحدث من آخر واحد انقبل:
// أمر مسجّل ما بينعاد. بيحجز لحدّ ٤٥ ثانية، فبيتنفّذ ع مهمّة لحاله: مهمّة الوصلة ما لازم تنام.
#define WIFI_CMD_WINDOW_MS (2 * 60 * 1000)
typedef struct { char ssid[33]; char pass[65]; } wifi_req_t;
static long long s_wifi_last_ms;   // آخر أمر انقبل

static void _wifi_switch_task(void *arg) {
    wifi_req_t *req = (wifi_req_t *)arg;
    wifi_switch_result_t r = wifi_sandy_switch(req->ssid, req->pass);
    mbedtls_platform_zeroize(req, sizeof(*req));
    free(req);
    // النتيجة بتبيّن بالنبضة الجاية (اسم الشبكة).
    ESP_LOGI(TAG, "wifi switch result=%d", (int)r);
    vTaskDelete(NULL);
}

static int _unhex(const char *hex, size_t n, unsigned char *out) {
    for (size_t i = 0; i < n; i++) {
        int hi = -1, lo = -1;
        for (int k = 0; k < 2; k++) {
            char c = (char)tolower((unsigned char)hex[2 * i + k]);
            int v = (c >= '0' && c <= '9') ? c - '0' : (c >= 'a' && c <= 'f') ? c - 'a' + 10 : -1;
            if (k == 0) hi = v; else lo = v;
        }
        if (hi < 0 || lo < 0) return -1;
        out[i] = (unsigned char)((hi << 4) | lo);
    }
    return 0;
}

// Signed: `ack` says no when it is refused, and yes just before it is tried (the network it
// answers on is about to go).
static bool _handle_wifi(const char *val, command_ack_t ack) {
    // The fields: ms, ssid hex (2..64), sealed hex (128), hmac (64).
    const char *f[4];
    if (strncmp(val, "wifi:", 5) != 0) {
        ESP_LOGW(TAG, "wifi refused: not a signed command");
        return false;
    }
    f[0] = val + 5;
    for (int i = 1; i < 4; i++) {
        const char *c = strchr(f[i - 1], ':');
        if (!c) { ESP_LOGW(TAG, "wifi refused: not a signed command"); return false; }
        f[i] = c + 1;
    }
    const size_t ms_len = (size_t)(f[1] - f[0] - 1);
    const size_t ssid_hex = (size_t)(f[2] - f[1] - 1);
    const size_t sealed_hex = (size_t)(f[3] - f[2] - 1);
    if (ms_len == 0 || ms_len > 15 || ssid_hex < 2 || ssid_hex > 64 || ssid_hex % 2 ||
        sealed_hex != 128 || strlen(f[3]) != 64) {
        ESP_LOGW(TAG, "wifi refused: malformed");
        return false;
    }
    long long ms = 0;
    for (size_t i = 0; i < ms_len; i++) {
        if (f[0][i] < '0' || f[0][i] > '9') { ESP_LOGW(TAG, "wifi refused: malformed"); return false; }
        ms = ms * 10 + (f[0][i] - '0');
    }

    struct timeval tv;
    gettimeofday(&tv, NULL);
    const long long now = (long long)tv.tv_sec * 1000 + tv.tv_usec / 1000;
    if (tv.tv_sec < 1700000000) { ESP_LOGW(TAG, "wifi refused: clock not set"); return false; }
    if (llabs(now - ms) > WIFI_CMD_WINDOW_MS) {
        ESP_LOGW(TAG, "wifi refused: signed %lld s away from now", (now - ms) / 1000);
        return false;
    }
    if (ms <= s_wifi_last_ms) { ESP_LOGW(TAG, "wifi refused: already taken (a replay)"); return false; }

    // The signed text, without the trailing ":<hmac>".
    char msg[256];
    int n = snprintf(msg, sizeof(msg), "wifi|%s|%.*s|%.*s|%.*s", identity()->node_id, (int)ms_len, f[0],
                     (int)ssid_hex, f[1], (int)sealed_hex, f[2]);
    if (n <= 0 || n >= (int)sizeof(msg)) return false;
    if (!voice_verify_signed(msg, f[3])) { ESP_LOGE(TAG, "wifi refused: bad signature"); return false; }

    wifi_req_t *req = calloc(1, sizeof(wifi_req_t));
    if (!req) return false;
    unsigned char sealed[64], stream[64];
    bool ok = _unhex(f[1], ssid_hex / 2, (unsigned char *)req->ssid) == 0 &&
              _unhex(f[2], sizeof(sealed), sealed) == 0;
    for (int i = 0; ok && i < 2; i++) {
        snprintf(msg, sizeof(msg), "wifi-pass|%s|%.*s|%d", identity()->node_id, (int)ms_len, f[0], i);
        ok = voice_key_hmac(msg, stream + 32 * i);
    }
    for (int i = 0; ok && i < 64; i++) req->pass[i] = (char)(sealed[i] ^ stream[i]);
    mbedtls_platform_zeroize(stream, sizeof(stream));
    mbedtls_platform_zeroize(sealed, sizeof(sealed));
    // Zero padding after the password; a name or password carrying a zero byte is not one.
    if (!ok || strlen(req->ssid) != ssid_hex / 2) {
        mbedtls_platform_zeroize(req, sizeof(*req));
        free(req);
        ESP_LOGW(TAG, "wifi refused: could not open it");
        return false;
    }
    s_wifi_last_ms = ms;
    ESP_LOGW(TAG, "signed wifi command — trying '%s'", req->ssid);
    ack(true);
    if (xTaskCreate(_wifi_switch_task, "wifi_switch", 6144, req, 5, NULL) != pdPASS) {
        mbedtls_platform_zeroize(req, sizeof(*req));
        free(req);
    }
    return true;
}

#if ENABLE_FACE
static void _handle_screen_size(const char *val) {
    screen_set_size(screen_size_from_name(val));
}

// Image chunk: seq 0 begins, seq total-1 ends; no separate begin/end commands.
static void _handle_screen_img(const char *val) {
    int seq = 0, total = 0, consumed = 0;
    if (sscanf(val, "%d:%d:%n", &seq, &total, &consumed) != 2 || consumed <= 0 ||
        seq < 0 || total <= 0 || seq >= total) {
        ESP_LOGW(TAG, "malformed image chunk header");
        return;
    }
    const char *b64 = val + consumed;
    size_t b64_len = strlen(b64);
    if (b64_len == 0) return;

    if (seq == 0 && !screen_image_begin(total)) return;

    // PSRAM: internal RAM is for voice.
    size_t out_len = 0;
    mbedtls_base64_decode(NULL, 0, &out_len, (const unsigned char *)b64, b64_len);
    if (out_len == 0 || out_len > 16384) {
        ESP_LOGW(TAG, "image chunk %d: bad size %u", seq, (unsigned)out_len);
        return;
    }
    uint8_t *raw = heap_caps_malloc(out_len, MALLOC_CAP_SPIRAM);
    if (!raw) { ESP_LOGW(TAG, "no PSRAM for image chunk"); return; }

    if (mbedtls_base64_decode(raw, out_len, &out_len,
                              (const unsigned char *)b64, b64_len) == 0) {
        screen_image_chunk(seq, raw, out_len);
        if (seq == total - 1) screen_image_end();
    } else {
        ESP_LOGW(TAG, "image chunk %d: base64 decode failed", seq);
    }
    free(raw);
}
#endif

// ─── Dispatch ───

#if ENABLE_FACE
// ── Proof of presence ──
// Pairing shows six server-sent digits on her face; typing them proves you're in front of her.
// Five minutes, like the server's code, then the face returns.
static esp_timer_handle_t s_pair_timer;
// What the screen showed with the code: anything put up since (owner text, a picture,
// the setup network's code) is not the timer's to take down.
static uint32_t s_pair_shown;

static void _pair_code_expired(void *arg) {
    (void)arg;
    if (screen_shown() == s_pair_shown) screen_dismiss();
}

static void _handle_pair_code(const char *val) {
    if (strlen(val) != 6) { ESP_LOGW(TAG, "pair code: not six digits"); return; }
    for (int i = 0; i < 6; i++) {
        if (val[i] < '0' || val[i] > '9') { ESP_LOGW(TAG, "pair code: not digits"); return; }
    }
    char text[80];
    // Both languages: no account is paired yet, so there is no user's language to pick.
    // Two groups of three, easy to read and type.
    snprintf(text, sizeof(text), "Pairing code\nرمز الربط\n\n%.3s  %.3s", val, val + 3);
    screen_show_text(text);
    s_pair_shown = screen_shown();
    buzzer_play(MELODY_NOTIFY);
    if (!s_pair_timer) {
        const esp_timer_create_args_t a = { .callback = _pair_code_expired, .name = "pair_code" };
        if (esp_timer_create(&a, &s_pair_timer) != ESP_OK) return;
    }
    esp_timer_stop(s_pair_timer);
    esp_timer_start_once(s_pair_timer, 5ULL * 60 * 1000 * 1000);
    ESP_LOGW(TAG, "showing a pairing code — someone is pairing this robot");
}
#endif

// Erase everything: "erase:<unix ms>:<hmac>", signed by the server with this board's key
// over "factory_reset|<node id>|<ms>" (node_store._wipe_board). A bare word is
// not enough for a command with no way back; the time stops a
// recorded one from being sent again later.
#define ERASE_WINDOW_MS (5 * 60 * 1000)

static bool _handle_factory_reset(const char *val, command_ack_t ack) {
    char ms_s[16] = {0};
    const char *mac = NULL;
    if (strncmp(val, "erase:", 6) == 0) {
        const char *p = val + 6;
        const char *c = strchr(p, ':');
        if (c && (size_t)(c - p) < sizeof(ms_s)) {
            memcpy(ms_s, p, (size_t)(c - p));
            mac = c + 1;
        }
    }
    long long ms = 0;
    for (const char *d = ms_s; *d; d++) {
        if (*d < '0' || *d > '9') { mac = NULL; break; }
        ms = ms * 10 + (*d - '0');
    }
    if (!mac || !ms_s[0]) { ESP_LOGW(TAG, "factory reset refused: not a signed command"); return false; }

    struct timeval tv;
    gettimeofday(&tv, NULL);
    const long long now = (long long)tv.tv_sec * 1000 + tv.tv_usec / 1000;
    if (tv.tv_sec < 1700000000) { ESP_LOGW(TAG, "factory reset refused: clock not set"); return false; }
    if (llabs(now - ms) > ERASE_WINDOW_MS) {
        ESP_LOGW(TAG, "factory reset refused: signed %lld s away from now", (now - ms) / 1000);
        return false;
    }
    char msg[80];
    snprintf(msg, sizeof(msg), "factory_reset|%s|%s", identity()->node_id, ms_s);
    if (!voice_verify_signed(msg, mac)) {
        ESP_LOGE(TAG, "factory reset refused: bad signature");
        return false;
    }
    ESP_LOGW(TAG, "signed factory reset — erasing");
    ack(true);
    wifi_sandy_factory_reset();   // بتمسح وبتعيد التشغيل، ما بترجع
    return true;
}

// What the face draws for the server: a card (face_cards.py), a reminder note, a held mood
// (face_events.py) and the line of what she is busy with (robot_busy.py).
#if ENABLE_FACE
#define FACE_CAPS ",\"screen_card\",\"screen_note\",\"mood_hold\",\"screen_busy\",\"idle_life\",\"idle_scenes\",\"idle_fill\""
#else
#define FACE_CAPS ""
#endif
// The radio's own socket (sandy_voice_radio.c): the server opens it on a board that says so.
#if SANDY_RADIO
#define RADIO_CAPS ",\"radio\""
#else
#define RADIO_CAPS ""
#endif

// Runs one ordinary command; false for a channel she does not have.
static bool _dispatch(const char *out, const char *val) {
    if      (!strcmp(out, "mood"))         _handle_mood(val);
    else if (!strcmp(out, "servo"))        _handle_servo(val);
    else if (!strcmp(out, "gesture"))      _handle_gesture(val);
    else if (!strcmp(out, "buzzer"))       _handle_buzzer(val);
    else if (!strcmp(out, "base"))         _handle_base(val);
    else if (!strcmp(out, "focus"))        _handle_focus(val);
    else if (!strcmp(out, "busy"))         _handle_busy(val);
    else if (!strcmp(out, "idle"))         _handle_idle(val);
    else if (!strcmp(out, "led"))          _handle_led(val);
    else if (!strcmp(out, "mic_l"))        _handle_mic_mute(MIC_LEFT,  val);
    else if (!strcmp(out, "mic_r"))        _handle_mic_mute(MIC_RIGHT, val);
    else if (!strcmp(out, "mic_l_gain"))   _handle_mic_gain(MIC_LEFT,  val);
    else if (!strcmp(out, "mic_r_gain"))   _handle_mic_gain(MIC_RIGHT, val);
    else if (!strcmp(out, "volume"))       _handle_volume(val);
    else if (!strcmp(out, "speaker_test")) _handle_speaker_test(val);
    else if (!strcmp(out, "screen"))       _handle_screen(val);
#if ENABLE_FACE
    else if (!strcmp(out, "new_look"))     face_set_new_look(!strcmp(val, "on"));
    else if (!strcmp(out, "pair_code"))    _handle_pair_code(val);
    else if (!strcmp(out, "screen_size"))  _handle_screen_size(val);
    else if (!strcmp(out, "screen_img"))   _handle_screen_img(val);
#endif
#if SANDY_RADIO
    // "open" only: no station and no link in it, the server decides what plays.
    else if (!strcmp(out, "radio") && !strcmp(val, "open")) voice_radio_open();
#endif
#if ENABLE_IR
    // "learn" arms the receiver; anything else is a code to replay.
    else if (!strcmp(out, "ir"))           ir_handle(val);
#endif
#if ENABLE_RANGE
    else if (!strcmp(out, "near") && range_fitted()) range_set_on(!strcmp(val, "on"));
#endif
    else if (!strcmp(out, "ota"))
        // Never a URL from the message: "force" (the owner's «update now») or nothing.
        ota_check_now(!strcmp(val, "force"));
    else {
        ESP_LOGW(TAG, "unknown output: %s", out);
        return false;
    }
    return true;
}

void commands_run(const char *out, const char *val, bool limited, command_ack_t ack) {
    // Safe mode: the body is off; only what can rescue her gets through.
    if (health_safe_mode() && strcmp(out, "wifi") && strcmp(out, "ota") &&
        strcmp(out, "factory_reset")) {
        ESP_LOGW(TAG, "safe mode — ignoring %s", out);
        ack(false);
        return;
    }
    // Nobody paired her: nothing but the pairing code and the signed erase.
    if (limited && strcmp(out, "pair_code") && strcmp(out, "factory_reset")) {
        ESP_LOGW(TAG, "not paired — ignoring %s", out);
        ack(false);
        return;
    }
    // These two say yes themselves, before they take the link down.
    if (!strcmp(out, "factory_reset")) {
        if (!_handle_factory_reset(val, ack)) ack(false);
    } else if (!strcmp(out, "wifi")) {
        if (!_handle_wifi(val, ack)) ack(false);
    } else {
        ack(_dispatch(out, val));
    }
}

// ─── What she declares ───

// Parts this robot declares, so the backend provisions them. Each `id` is a channel
// handled above; `kind` must be in node_store.KNOWN_CAPABILITIES or the backend drops it.
static const char *OUTPUTS_JSON =
    "["
      "{\"id\":\"mood\",\"kind\":\"pwm\"},"
      "{\"id\":\"servo\",\"kind\":\"servo\"},"
      "{\"id\":\"gesture\",\"kind\":\"servo\"},"
      "{\"id\":\"led\",\"kind\":\"pwm\"},"
      "{\"id\":\"buzzer\",\"kind\":\"buzzer\"},"
      "{\"id\":\"mic_l\",\"kind\":\"audio\"},"
      "{\"id\":\"mic_r\",\"kind\":\"audio\"},"
      "{\"id\":\"mic_l_gain\",\"kind\":\"audio\"},"
      "{\"id\":\"mic_r_gain\",\"kind\":\"audio\"},"
      "{\"id\":\"volume\",\"kind\":\"audio\"},"
      "{\"id\":\"speaker_test\",\"kind\":\"audio\"},"
      "{\"id\":\"screen\",\"kind\":\"pwm\"},"
#if ENABLE_FACE
      "{\"id\":\"new_look\",\"kind\":\"relay\"},"
#endif
#if ENABLE_IR
      "{\"id\":\"ir\",\"kind\":\"ir\"},"
#endif
      "{\"id\":\"screen_size\",\"kind\":\"pwm\"}"
    "]";

const char *commands_outputs_json(void) {
#if ENABLE_RANGE
    // The one part a board may lack: declared only by one whose sensor answered.
    static char with_near[832];
    if (range_fitted()) {
        const int n = snprintf(with_near, sizeof(with_near), "%.*s,{\"id\":\"near\",\"kind\":\"relay\"}]",
                               (int)strlen(OUTPUTS_JSON) - 1, OUTPUTS_JSON);
        if (n > 0 && n < (int)sizeof(with_near)) return with_near;
    }
#endif
    return OUTPUTS_JSON;
}

const char *commands_capabilities_json(void) {
    return "[\"servo\",\"pwm\",\"buzzer\",\"audio\",\"events\"" FACE_CAPS RADIO_CAPS "]";
}

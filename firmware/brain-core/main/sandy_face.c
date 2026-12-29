// Sandy's face: native LVGL objects, so blinks and eye moves repaint only the changed region.
//
// This file: her mood and the calls the rest of the robot makes. The parts, with what they share
// in sandy_face_priv.h:
//   _lcd    the display and LVGL's task     _build  the objects, made once
//   _look   eyes, brows and mouth           _focus  the focus ring
//   _lines  the banner and the busy pill    _moves  how each small move looks
//   _life   which small move plays, and when
//   _switch the old look or the new one (sandy_home.h), and what each mood is in the new one

#include "sandy_face.h"
#include "sandy_face_priv.h"
#include "sandy_screen.h"

#include <string.h>

#include "freertos/task.h"

#include "driver/ledc.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_timer.h"

static const char *TAG = "face";

// ─── The LVGL task and its lock ───
#define LVGL_TASK_STACK         6144
#define LVGL_TASK_PRIORITY      5
SemaphoreHandle_t      s_mutex;

volatile sandy_mood_t s_mood = MOOD_IDLE;

bool      s_sleep_asked;                // «good night» on a call: asleep once it ends

_Atomic int64_t s_last_active_ms;  // last interaction, for the sleep timer

// ── Stuck-face watchdog (see face_set_session_active) ──
// Transient expressions (curious, focused, talking-happy) only make sense during
// a conversation; other moods may stay.
static _Atomic int64_t s_mood_set_ms;     // when the current expression started
volatile bool    s_session_live;   // a voice session is genuinely open
volatile bool    s_mood_from_app;  // owner's choice; the watchdog leaves it

// App moods last half an hour.
#define FACE_APP_MOOD_TTL_MS (30 * 60 * 1000)

// Well past a normal wake-word-to-session gap, even on a slow network.
#define FACE_STUCK_AFTER_MS 6000

static bool mood_is_transient(sandy_mood_t m) {
    return m == MOOD_CURIOUS || m == MOOD_FOCUSED || m == MOOD_HAPPY || m == MOOD_LISTENING;
}

// ─── Backlight: dims as she falls asleep ───
#define BL_AWAKE   200
#define BL_ASLEEP  24
static void backlight_step(void) {
    static int duty = BL_AWAKE;
    const int target = (s_mood == MOOD_SLEEPY) ? BL_ASLEEP : BL_AWAKE;
    if (duty == target) return;
    // Dim slowly, wake at once.
    duty = target > duty ? target : (duty - 4 < target ? target : duty - 4);
    ledc_set_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_2, duty);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_2);
}

// Her face in a focus session follows the time: focused, a bit tired in the last fifth of a
// focus, happy on a break. Existing looks, so no new mood goes on the wire.
enum { FOCUS_FACE_NONE = -1, FOCUS_FACE_FOCUSED, FOCUS_FACE_TIRED, FOCUS_FACE_BREAK };
static const sandy_mood_t FOCUS_LOOK[] = { MOOD_FOCUSED, MOOD_BORED, MOOD_HAPPY };

static int focus_face_for(int phase, int remaining, int total) {
    if (phase == 2) return FOCUS_FACE_BREAK;
    if (phase != 1) return FOCUS_FACE_NONE;
    if (total > 0 && remaining * 5 < total) return FOCUS_FACE_TIRED;
    return FOCUS_FACE_FOCUSED;
}

void mood_timer_cb(lv_timer_t *t) {
    (void)t;
    static int last = -1;
    if (look_switch()) last = -1;
    int face = FOCUS_FACE_NONE;
    // Only over her resting face: a call, the app's mood or a reaction of hers wins.
    if (s_focus_phase != 0 && !s_session_live && !s_mood_from_app && s_mood == MOOD_IDLE) {
        face = focus_face_for(s_focus_phase, focus_remaining_now(esp_timer_get_time() / 1000),
                              s_focus_total);
    }
    int key = face != FOCUS_FACE_NONE ? (int)MOOD_COUNT + face : (int)s_mood;
    // A small move owns her face till it ends; it puts her mood's look back itself.
    if (key != last && !s_life_on) {
        last = key;
        apply_look(face != FOCUS_FACE_NONE ? FOCUS_LOOK[face] : s_mood);
    }
    home_follow();
    backlight_step();
}

// Every half second: a transient face with no session is dropped, whatever
// failed to clear it.
void stuck_face_timer_cb(lv_timer_t *t) {
    (void)t;
    if (s_mood_from_app) {
        int64_t now = esp_timer_get_time() / 1000;
        if (now - s_mood_set_ms > FACE_APP_MOOD_TTL_MS) {
            ESP_LOGI(TAG, "the app's mood has had its half hour — back to idle");
            face_set_mood(MOOD_IDLE);
        }
        return;
    }
    if (s_session_live) return;
    if (!mood_is_transient(s_mood)) return;

    int64_t now = esp_timer_get_time() / 1000;
    if (s_mood_set_ms == 0 || now - s_mood_set_ms < FACE_STUCK_AFTER_MS) return;

    // Warn: something upstream failed silently.
    ESP_LOGW(TAG, "expression %d stuck %lldms with no session — back to idle",
             (int)s_mood, now - s_mood_set_ms);
    face_set_mood(MOOD_IDLE);
}

void screen_timer_cb(lv_timer_t *t) {
    (void)t;
    screen_lvgl_tick();
}

// Idle for FACE_SLEEP_AFTER_MS → doze; face_set_mood resets the clock.
void sleep_timer_cb(lv_timer_t *t) {
    if (s_mood != MOOD_IDLE) return;
    if (s_sleep_asked && !s_session_live) {   // he said good night on the call: asleep now
        s_sleep_asked = false;
        s_mood = MOOD_SLEEPY;
        g_current_mood = MOOD_SLEEPY;
        return;
    }
    if (s_focus_phase != 0) return;   // awake with him through a session
    int64_t now = esp_timer_get_time() / 1000;
    if (s_last_active_ms == 0) s_last_active_ms = now;   // boot counts as activity
    if (now - s_last_active_ms > FACE_SLEEP_AFTER_MS) {
        s_mood = MOOD_SLEEPY;
        g_current_mood = MOOD_SLEEPY;
        ESP_LOGI(TAG, "dozing off (idle %d min)", (int)((now - s_last_active_ms) / 60000));
    }
}

// ─── Public API ───
esp_err_t face_init(void) {
    // Return errors instead of aborting: face_set_* only writes variables, so the robot runs without a face.
    s_mutex = xSemaphoreCreateMutex();
    if (!s_mutex) return ESP_ERR_NO_MEM;
    ESP_RETURN_ON_ERROR(face_lcd_init(), TAG, "display");
    ESP_RETURN_ON_ERROR(face_lvgl_init(), TAG, "lvgl");
    if (xSemaphoreTake(s_mutex, portMAX_DELAY)) {
        build_face();
        xSemaphoreGive(s_mutex);
    }
    // Core 0: core 1 carries the audio (the amp, the mics, the echo cancelling's feed).
    if (xTaskCreatePinnedToCore(face_lvgl_task, "lvgl", LVGL_TASK_STACK, NULL,
                                LVGL_TASK_PRIORITY, NULL, 0) != pdPASS) {
        ESP_LOGE(TAG, "no memory for the display task — the face will not move");
        return ESP_ERR_NO_MEM;
    }
    ESP_LOGI(TAG, "ready — ST7789, LVGL object face");
    return ESP_OK;
}

// The moods by their names on the wire: the link's `mood` command and the voice
// server's mood frames (voice_ws/face.py sends these names).
static const struct { const char *name; sandy_mood_t mood; } MOOD_MAP[] = {
    {"idle",        MOOD_IDLE},       {"happy",       MOOD_HAPPY},
    {"curious",     MOOD_CURIOUS},    {"sad",         MOOD_SAD},
    {"alert",       MOOD_ALERT},      {"surprised",   MOOD_SURPRISED},
    {"big_happy",   MOOD_BIG_HAPPY},  {"focused",     MOOD_FOCUSED},
    {"bored",       MOOD_BORED},      {"excited",     MOOD_EXCITED},
    {"love",        MOOD_LOVE},       {"angry",       MOOD_ANGRY},
    {"confused",    MOOD_CONFUSED},   {"thinking",    MOOD_THINKING},
    {"sleepy",      MOOD_SLEEPY},     {"shy",         MOOD_SHY},
    {"proud",       MOOD_PROUD},      {"worried",     MOOD_WORRIED},
    {"playful",     MOOD_PLAYFUL},    {"calm",        MOOD_CALM},
    {"grumpy",      MOOD_GRUMPY},     {"hopeful",     MOOD_HOPEFUL},
    {"grateful",    MOOD_GRATEFUL},   {"disappointed",MOOD_DISAPPOINTED},
    {"silly",       MOOD_SILLY},      {"listening",   MOOD_LISTENING},
};

bool face_mood_by_name(const char *name, sandy_mood_t *out) {
    if (!name || !out) return false;
    for (size_t i = 0; i < sizeof(MOOD_MAP) / sizeof(MOOD_MAP[0]); i++) {
        if (!strcmp(name, MOOD_MAP[i].name)) {
            *out = MOOD_MAP[i].mood;
            return true;
        }
    }
    return false;
}

const char *face_mood_name(sandy_mood_t mood) {
    for (size_t i = 0; i < sizeof(MOOD_MAP) / sizeof(MOOD_MAP[0]); i++) {
        if (MOOD_MAP[i].mood == mood) return MOOD_MAP[i].name;
    }
    return "";
}

void face_set_mood_from_app(sandy_mood_t mood) {
    if (mood >= MOOD_COUNT) return;
    face_set_mood(mood);
    s_mood_from_app = (mood != MOOD_IDLE);
}

void face_set_mood(sandy_mood_t mood) {
    if (mood < MOOD_COUNT) {
        s_mood_from_app = false;   // the robot's own expression takes over
        s_mood = mood;
        g_current_mood = mood;
        // Expressive moods reset the sleep clock (idle/sleepy don't).
        if (mood != MOOD_IDLE && mood != MOOD_SLEEPY) {
            s_last_active_ms = esp_timer_get_time() / 1000;
        }
        // For the stuck-face watchdog.
        s_mood_set_ms = esp_timer_get_time() / 1000;
    }
}

void face_set_session_active(bool active) {
    s_session_live = active;
}


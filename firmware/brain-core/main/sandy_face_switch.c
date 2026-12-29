// Her two looks: the face of LVGL objects (sandy_face_look.c, _moves.c) and the Sandy who lives
// inside the screen (sandy_home.h). One switch, `new_look`, turned from the app, the chat, a call
// or the robot, kept in NVS, off until he turns it on. This file is all that knows of both: what
// her mood means for the new one, and what changes places as the switch turns.

#include "sandy_face_priv.h"
#include "sandy_health.h"
#include "sandy_home.h"
#include "sandy_home_rig.h"
#include "sandy_nvs.h"
#include "sandy_screen_text.h"
#if ENABLE_VOICE
#include "sandy_voice.h"
#endif

#include <string.h>

#include "esp_log.h"
#include "esp_timer.h"
#include "nvs.h"

static const char *TAG = "face";

#define LOOK_NS  "sandy"
#define LOOK_KEY "new_look"
#define CRASHES_TO_OLD  2          // this many in a row and she is back in the old look, before safe mode
#define SPEAKS_FOR_MS   900        // quiet for less than this she is still speaking
#define ASLEEP_AFTER_MS 8000       // sleepy for this long she goes to sleep, night cap and all
#define SLEEP_MS        3600000
#define WALL_FOR_MS     (10 * 60 * 1000)   // a reminder not said again in this long comes down

static atomic_bool  s_wanted;      // from any task; the LVGL task follows
static lv_timer_t  *s_old_timers[4];
static int          s_old_count;
static sandy_mood_t s_asked = MOOD_IDLE;   // the look asked for last (LVGL task only, as the rest)
static int          s_shown = -1;          // the HOME_MOOD_* it became
static int64_t      s_shown_ms, s_heard_ms;
static bool         s_asleep;
static char         s_wall_text[128];      // from the link's task, under s_mutex
static int64_t      s_wall_until_ms;
static bool         s_wall_dirty, s_wall_up;

void face_set_new_look(bool on) {
    if (atomic_exchange(&s_wanted, on) == on) return;
    nvs_save_deferred(LOOK_NS, LOOK_KEY, NVS_VAL_I32, on ? 1 : 0);
}
bool face_new_look(void) { return atomic_load(&s_wanted); }

// Once her face is built.
void look_init(void) {
    nvs_handle_t h;
    int32_t on = 0;
    if (nvs_open(LOOK_NS, NVS_READONLY, &h) == ESP_OK) {
        nvs_get_i32(h, LOOK_KEY, &on);   // absent leaves the old look
        nvs_close(h);
    }
    atomic_store(&s_wanted, on != 0);
    if (on && health_crashes() >= CRASHES_TO_OLD) {
        ESP_LOGW(TAG, "%d crashes in a row: back to the old look", health_crashes());
        face_set_new_look(false);
        nvs_flush_deferred();   // now: a third crash may come before it is saved
    }
    look_switch();   // the look he left her with, from her first picture on
}

void old_look_timer(lv_timer_t *t) {
    if (s_old_count < (int)(sizeof(s_old_timers) / sizeof(s_old_timers[0]))) s_old_timers[s_old_count++] = t;
}

// LVGL task: the switch turned since the last time. True when her look has to be put on again.
bool look_switch(void) {
    const bool on = face_new_look();
    if (on == home_on()) return false;
    if (on && !home_open(s_focus_time)) {
        atomic_store(&s_wanted, false);   // no memory: the old look stays, and she says so
        return false;
    }
    if (!on) home_close();
    s_shown = -1;
    s_wall_dirty = true;
    s_wall_up = false;
    focus_place(on);
    for (int i = 0; i < s_old_count; i++) {
        if (on) lv_timer_pause(s_old_timers[i]);
        else lv_timer_resume(s_old_timers[i]);
    }
    ESP_LOGI(TAG, "%s look", on ? "new" : "old");
    return true;
}

// ─── The new look's moods ───

static bool speaks(int64_t now) {
#if ENABLE_VOICE
    if (voice_output_level() > 6) s_heard_ms = now;
#endif
    return s_session_live && s_heard_ms != 0 && now - s_heard_ms < SPEAKS_FOR_MS;
}

// Her own expressions of a conversation are not moods: hearing the wake word, waiting for his
// words and saying hers have a pose each.
static int home_mood_for(sandy_mood_t mood, int64_t now) {
    const bool her_own = mood == s_mood && !s_mood_from_app;
    const bool talks = her_own && speaks(now);
    if (her_own) {
        const bool plain = mood == MOOD_IDLE || mood == MOOD_HAPPY || mood == MOOD_FOCUSED ||
                           mood == MOOD_CURIOUS || mood == MOOD_LISTENING || mood == MOOD_THINKING;
        if (talks && plain) return HOME_MOOD_SPEAKING;
        if (mood == MOOD_FOCUSED || (mood == MOOD_CURIOUS && !s_session_live)) return HOME_MOOD_LISTENING;
    }
    const int named = home_mood_named(face_mood_name(mood));
    return named < 0 ? HOME_MOOD_IDLE : named;
}

void home_look(sandy_mood_t mood) {
    s_asked = mood;
    s_shown = -1;
    home_follow();
}

void face_set_wall(const char *line) {
    const bool locked = s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(500)) == pdTRUE;
    if (s_mutex && !locked) return;   // the display is busy; the next beat says it again
    char text[sizeof(s_wall_text)];
    copy_letters(text, sizeof(text), line ? line : "");
    screen_text_western_digits(text);   // LVGL draws Arabic digits backwards
    s_wall_dirty |= strcmp(text, s_wall_text) != 0;
    memcpy(s_wall_text, text, sizeof(text));
    s_wall_until_ms = esp_timer_get_time() / 1000 + WALL_FOR_MS;
    if (locked) xSemaphoreGive(s_mutex);
}

// A focus session has its own words up there, and so has the pill of what she is busy with.
static void follow_wall(int64_t now) {
    const bool up = s_wall_text[0] && now < s_wall_until_ms && s_focus_phase == 0 &&
                    lv_obj_has_flag(s_busy, LV_OBJ_FLAG_HIDDEN);
    if (up == s_wall_up && !(up && s_wall_dirty)) return;
    s_wall_up = up;
    s_wall_dirty = false;
    home_wall(up ? s_wall_text : "");
}

// LVGL task, with her mood: a call goes from listening to speaking and back under one mood.
void home_follow(void) {
    if (!home_on()) return;
    const int64_t now = esp_timer_get_time() / 1000;
    follow_wall(now);
    if (s_life_on) return;
    const int mood = home_mood_for(s_asked, now);
    if (mood != s_shown) {
        s_shown = mood;
        s_shown_ms = now;
        s_asleep = false;
        home_slow(false);
        home_mood(mood);
        return;
    }
    const bool dozes = mood == HOME_MOOD_SLEEPY && !s_mood_from_app && !s_session_live;
    if (dozes && now - s_shown_ms > (s_asleep ? SLEEP_MS : ASLEEP_AFTER_MS)) {
        s_asleep = true;
        s_shown_ms = now;
        home_slow(true);
        home_play(HOME_PLAY_SLEEP, SLEEP_MS);
    }
}

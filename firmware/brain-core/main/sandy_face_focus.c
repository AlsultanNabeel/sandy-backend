// A focus session on her face: the ring, the time, the round dots and what he is focusing on.

#include "sandy_face_priv.h"
#include "sandy_screen_text.h"

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "esp_log.h"
#include "esp_timer.h"

static const char *TAG = "face";

// ─── Focus: a ring on the screen's edge around her face, the time small under her mouth ───
lv_obj_t *s_focus_ring;     // the countdown arc, behind her face
lv_obj_t *s_focus_time;     // mm:ss under her mouth
lv_obj_t *s_focus_dot[FOCUS_DOTS_MAX];
// What he is focusing on, one line above her brows: written from the link's task under
// s_mutex, drawn by the LVGL task.
lv_obj_t *s_focus_label;
char      s_focus_label_text[192];   // the server sends at most 40 characters
static bool      s_focus_label_dirty;

volatile int     s_focus_phase = 0;       // 0 off, 1 focus, 2 break
static volatile int     s_focus_remaining = 0;   // seconds, as last told by the cloud
volatile int     s_focus_total = 0;       // seconds in the current phase
static volatile int     s_focus_rounds = 0;      // rounds he planned (0: an older server)
static volatile int     s_focus_done = 0;        // rounds finished
static _Atomic int64_t s_focus_set_ms = 0;       // when we received the above (local ms)

// Seconds left in the phase: counted down locally between cloud updates.
int focus_remaining_now(int64_t now_ms) {
    int remaining = s_focus_remaining - (int)((now_ms - s_focus_set_ms) / 1000);
    return remaining < 0 ? 0 : remaining;
}

// Where her pupil goes to look at the ring's moving end: the arc starts at the top and runs
// clockwise for the share of the phase that is left.
void focus_ring_tip(int64_t now_ms, int *dx, int *dy) {
    int total = s_focus_total > 0 ? s_focus_total : 1;
    float left = (float)focus_remaining_now(now_ms) / (float)total;
    if (left > 1.0f) left = 1.0f;
    float a = 2.0f * (float)M_PI * left;
    *dx = (int)lroundf(GAZE_MAX * sinf(a));
    *dy = (int)lroundf(-GAZE_MAX * cosf(a));
}

static int s_dots_dy = FOCUS_DOTS_DY;
static int s_dots_shown = -1;   // rounds * 100 + done, as drawn

// LVGL task: the ring goes behind the old face but before the new look, which fills the screen.
void focus_place(bool new_look) {
    s_dots_dy = new_look ? FOCUS_NEW_DOTS_DY : FOCUS_DOTS_DY;
    s_dots_shown = -1;
    lv_obj_align(s_focus_time, LV_ALIGN_CENTER, 0, new_look ? FOCUS_NEW_TIME_DY : FOCUS_TIME_DY);
    if (new_look) lv_obj_move_to_index(s_focus_ring, (int32_t)lv_obj_get_index(s_focus_time));
    else lv_obj_move_to_index(s_focus_ring, 1);   // just over her head's outline, as it was made
}

// The round dots: `rounds` of them centred under the time, the first `done` filled green,
// the rest hollow; none for 0. LVGL task.
static void focus_dots_show(int rounds, int done) {
    if (rounds < 0) rounds = 0;
    if (rounds > FOCUS_DOTS_MAX) rounds = FOCUS_DOTS_MAX;
    const int x0 = TFT_WIDTH / 2 - (rounds * FOCUS_DOT_STEP - (FOCUS_DOT_STEP - FOCUS_DOT_D)) / 2;
    for (int i = 0; i < FOCUS_DOTS_MAX; i++) {
        lv_obj_t *d = s_focus_dot[i];
        if (i >= rounds) {
            lv_obj_add_flag(d, LV_OBJ_FLAG_HIDDEN);
            continue;
        }
        lv_obj_set_pos(d, x0 + i * FOCUS_DOT_STEP, TFT_HEIGHT / 2 + s_dots_dy - FOCUS_DOT_D / 2);
        lv_obj_set_style_bg_opa(d, i < done ? LV_OPA_COVER : LV_OPA_TRANSP, 0);
        lv_obj_set_style_bg_color(d, lv_color_hex(0x21D07A), 0);
        lv_obj_clear_flag(d, LV_OBJ_FLAG_HIDDEN);
    }
}

// LVGL task: the ring and the time around her face while a session is live.
// face_set_focus only writes the volatiles.
void focus_timer_cb(lv_timer_t *t) {
    (void)t;
    static int shown_sec = -1;
    static int shown_phase = 0;
    int phase = s_focus_phase;
    if (phase == 0) {
        if (!lv_obj_has_flag(s_focus_ring, LV_OBJ_FLAG_HIDDEN)) {
            lv_obj_add_flag(s_focus_ring, LV_OBJ_FLAG_HIDDEN);
            lv_obj_add_flag(s_focus_time, LV_OBJ_FLAG_HIDDEN);
            lv_obj_add_flag(s_focus_label, LV_OBJ_FLAG_HIDDEN);
            focus_dots_show(0, 0);
        }
        shown_sec = -1;
        s_dots_shown = -1;
        return;
    }
    if (s_focus_label_dirty) {   // under s_mutex: the LVGL task holds it here
        s_focus_label_dirty = false;
        lv_label_set_text(s_focus_label, s_focus_label_text);
    }
    if (s_focus_label_text[0] && lv_obj_has_flag(s_focus_label, LV_OBJ_FLAG_HIDDEN)) {
        lv_obj_clear_flag(s_focus_label, LV_OBJ_FLAG_HIDDEN);
    } else if (!s_focus_label_text[0] && !lv_obj_has_flag(s_focus_label, LV_OBJ_FLAG_HIDDEN)) {
        lv_obj_add_flag(s_focus_label, LV_OBJ_FLAG_HIDDEN);
    }
    int rounds = s_focus_rounds, done = s_focus_done;
    if (rounds * 100 + done != s_dots_shown) {
        s_dots_shown = rounds * 100 + done;
        focus_dots_show(rounds, done);
    }
    int64_t now = esp_timer_get_time() / 1000;
    int remaining = focus_remaining_now(now);
    int total = s_focus_total > 0 ? s_focus_total : 1;
    int val = (int)((int64_t)remaining * 1000 / total);
    if (val < 0) val = 0;
    if (val > 1000) val = 1000;

    uint32_t col = (phase == 2) ? 0x21D07A : 0xFF8C00;   // break green / focus orange
    lv_arc_set_value(s_focus_ring, val);
    if (phase != shown_phase) {   // setting a style redraws the whole ring, even to the same colour
        shown_phase = phase;
        lv_obj_set_style_arc_color(s_focus_ring, lv_color_hex(col), LV_PART_INDICATOR);
        lv_obj_set_style_text_color(s_focus_time, lv_color_hex(col), 0);
    }

    if (remaining != shown_sec) {   // a new label repaints, so only once a second
        shown_sec = remaining;
        char buf[16];
        snprintf(buf, sizeof(buf), "%d:%02d", remaining / 60, remaining % 60);
        lv_label_set_text(s_focus_time, buf);
    }
    if (lv_obj_has_flag(s_focus_ring, LV_OBJ_FLAG_HIDDEN)) {
        lv_obj_clear_flag(s_focus_ring, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_focus_time, LV_OBJ_FLAG_HIDDEN);
    }
}

void face_set_focus(int phase, int remaining_sec, int total_sec, int rounds, int rounds_done) {
    s_focus_rounds    = rounds < 0 ? 0 : rounds;
    s_focus_done      = rounds_done < 0 ? 0 : rounds_done;
    s_focus_phase     = phase;
    s_focus_remaining = remaining_sec < 0 ? 0 : remaining_sec;
    s_focus_total     = total_sec < 0 ? 0 : total_sec;
    s_focus_set_ms    = esp_timer_get_time() / 1000;
    // A live focus session counts as activity, and wakes her if she dozed off.
    if (phase != 0) {
        s_last_active_ms = s_focus_set_ms;
        if (s_mood == MOOD_SLEEPY) {
            s_mood = MOOD_IDLE;
            g_current_mood = MOOD_IDLE;
        }
    }
}

void face_set_focus_label(const char *text) {
    // From the link's task: a bounded wait, as for the banner.
    if (text == NULL) text = "";
    const bool locked = s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(500)) == pdTRUE;
    if (s_mutex && !locked) {
        ESP_LOGW(TAG, "focus label not updated: the display is busy");
        return;
    }
    size_t n = strlen(text);
    if (n > sizeof(s_focus_label_text) - 1) {
        n = sizeof(s_focus_label_text) - 1;
        while (n > 0 && ((unsigned char)text[n] & 0xC0) == 0x80) n--;   // a whole letter
    }
    memcpy(s_focus_label_text, text, n);
    s_focus_label_text[n] = '\0';
    screen_text_western_digits(s_focus_label_text);   // LVGL draws Arabic digits backwards
    s_focus_label_dirty = true;
    if (locked) xSemaphoreGive(s_mutex);
}

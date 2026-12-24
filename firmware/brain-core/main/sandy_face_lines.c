// The short lines of text over her face: the status banner and the pill of what she is busy with.

#include "sandy_face_priv.h"
#include "sandy_screen_text.h"

#include <string.h>   // strncpy for the status banner

#include "esp_log.h"
#include "esp_timer.h"

static const char *TAG = "face";

// Status banner: written from any task, drawn by the LVGL task.
lv_obj_t *s_banner;
static char      s_banner_text[32];   // the longest, "UPDATING - DO NOT UNPLUG", is 24
static bool      s_banner_dirty;

// What she is busy with (radio, the browser, background jobs): one line at a time in a dark
// pill with her cyan rim above her brows, the next every BUSY_TURN_MS. Written from the link's
// task under s_mutex, drawn by the LVGL task.
#define BUSY_TURN_MS   4000
lv_obj_t *s_busy;
static char      s_busy_text[FACE_BUSY_LINES][128];   // the server sends at most 32 characters
static int       s_busy_n;
static bool      s_busy_dirty;

// LVGL task: the busy pill, turning to the next line every BUSY_TURN_MS. A focus session's
// label owns the line above her brows while it shows, so the pill waits under it.
void busy_timer_cb(lv_timer_t *t) {
    (void)t;
    static int shown = -1;          // the line drawn, -1 for none, -2 for a move's line
    static int64_t turned_ms = 0;
    if (s_busy == NULL) return;
    int64_t now = esp_timer_get_time() / 1000;
    int n = s_busy_n;
    bool covered = s_focus_phase != 0 && s_focus_label_text[0];
    // A move's line (`idle`), for its time, only when nothing she is busy with needs the pill.
    if (n == 0 && !covered && s_glance_text[0] && now < s_glance_until_ms) {
        if (shown != -2 || s_glance_dirty || lv_obj_has_flag(s_busy, LV_OBJ_FLAG_HIDDEN)) {
            s_glance_dirty = false;
            lv_label_set_text(s_busy, s_glance_text);
            lv_obj_clear_flag(s_busy, LV_OBJ_FLAG_HIDDEN);
            shown = -2;
        }
        return;
    }
    if (n == 0 || covered) {
        if (!lv_obj_has_flag(s_busy, LV_OBJ_FLAG_HIDDEN)) lv_obj_add_flag(s_busy, LV_OBJ_FLAG_HIDDEN);
        if (s_busy_dirty) s_busy_dirty = false;
        shown = -1;
        return;
    }
    int next = shown;
    if (s_busy_dirty || shown < 0 || shown >= n) {
        s_busy_dirty = false;
        next = 0;
    } else if (n > 1 && now - turned_ms >= BUSY_TURN_MS) {
        next = (shown + 1) % n;
    }
    if (next != shown || lv_obj_has_flag(s_busy, LV_OBJ_FLAG_HIDDEN)) {
        lv_label_set_text(s_busy, s_busy_text[next]);
        lv_obj_clear_flag(s_busy, LV_OBJ_FLAG_HIDDEN);
        shown = next;
        turned_ms = now;
    }
}

void banner_timer_cb(lv_timer_t *t) {
    (void)t;
    if (!s_banner_dirty || s_banner == NULL) return;
    s_banner_dirty = false;
    if (s_banner_text[0] == '\0') {
        lv_obj_add_flag(s_banner, LV_OBJ_FLAG_HIDDEN);
        return;
    }
    lv_label_set_text(s_banner, s_banner_text);
    lv_obj_clear_flag(s_banner, LV_OBJ_FLAG_HIDDEN);
    // Always in front: the picture panel would hide it.
    lv_obj_move_foreground(s_banner);
}

// `src` into `dst` (`cap` bytes with its end), never cutting a letter in half.
void copy_letters(char *dst, size_t cap, const char *src) {
    size_t n = strlen(src);
    if (n > cap - 1) {
        n = cap - 1;
        while (n > 0 && ((unsigned char)src[n] & 0xC0) == 0x80) n--;   // a whole letter
    }
    memcpy(dst, src, n);
    dst[n] = '\0';
}

void face_set_banner(const char *text) {
    // Called from Wi-Fi/websocket handlers: a bounded wait. The LVGL task reads the text in
    // banner_timer_cb under s_mutex, so it is copied under it too, never half old, half new.
    if (text == NULL) text = "";
    const bool locked = s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(500)) == pdTRUE;
    if (s_mutex && !locked) {
        ESP_LOGW(TAG, "banner not updated: the display is busy");
        return;
    }
    strncpy(s_banner_text, text, sizeof(s_banner_text) - 1);
    s_banner_text[sizeof(s_banner_text) - 1] = '\0';
    s_banner_dirty = true;
    if (locked) xSemaphoreGive(s_mutex);
}

void face_set_busy(const char *const *lines, int n) {
    // From the link's task: a bounded wait, as for the banner.
    if (lines == NULL || n < 0) n = 0;
    if (n > FACE_BUSY_LINES) n = FACE_BUSY_LINES;
    const bool locked = s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(500)) == pdTRUE;
    if (s_mutex && !locked) {
        ESP_LOGW(TAG, "busy line not updated: the display is busy");
        return;
    }
    for (int i = 0; i < n; i++) {
        copy_letters(s_busy_text[i], sizeof(s_busy_text[i]), lines[i] ? lines[i] : "");
        screen_text_western_digits(s_busy_text[i]);   // LVGL draws Arabic digits backwards
    }
    s_busy_n = n;
    s_busy_dirty = true;
    if (locked) xSemaphoreGive(s_mutex);
}

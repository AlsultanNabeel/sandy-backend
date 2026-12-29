#include "sandy_home.h"
#include "sandy_home_paint.h"
#include "sandy_screen.h"
#include "config.h"
#if ENABLE_VOICE
#include "sandy_voice.h"
#endif

#include <stdatomic.h>
#include <string.h>

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "misc/lv_txt_ap.h"

static const char *TAG = "home";

extern const uint8_t s_room[] asm("_binary_room_bin_start");

#define FRAME_MS       60       // fifteen pictures a second and a bit
#define SLOW_FRAME_MS  120
// Where her wall is free: over her head, right of the shelves.
#define WALL_X  98
#define WALL_Y  6
#define WALL_W  136
#define WALL_LINE 24            // the font's; three whole lines
#define WALL_H  (3 * WALL_LINE)
#define SAY_EVERY_US   (60 * 1000 * 1000)   // how fast she is, in the log

static atomic_bool   s_on;
static lv_obj_t     *s_view;
static lv_timer_t   *s_timer;
static home_rig_t   *s_rig;
static home_paint_t *s_paint;
static uint8_t      *s_wall;        // how light each pixel of what hangs there is
static bool          s_slow;
static int64_t       s_last_us;     // the last picture
static int64_t       s_drawn_us;    // painting since then
static int64_t       s_said_us, s_busy_us;
static int           s_frames;

bool home_on(void) { return atomic_load(&s_on); }

static void draw(lv_event_t *e) {
    lv_draw_ctx_t *ctx = lv_event_get_draw_ctx(e);
    lv_area_t a;
    if (!_lv_area_intersect(&a, ctx->clip_area, &s_view->coords)) return;
    const int stride = lv_area_get_width(ctx->buf_area);
    uint16_t *out = (uint16_t *)ctx->buf + (a.y1 - ctx->buf_area->y1) * stride + (a.x1 - ctx->buf_area->x1);
    const int64_t from = esp_timer_get_time();
    home_paint(s_paint, (home_rect_t){ a.x1, a.y1, a.x2, a.y2 }, out, stride, LV_COLOR_16_SWAP);
    s_drawn_us += esp_timer_get_time() - from;
}

// She covers all that is under her, so none of it is drawn.
static void view_event(const lv_obj_class_t *class_p, lv_event_t *e);
static const lv_obj_class_t VIEW = {
    .base_class = &lv_obj_class, .event_cb = view_event, .instance_size = sizeof(lv_obj_t),
};
static void view_event(const lv_obj_class_t *class_p, lv_event_t *e) {
    (void)class_p;
    switch (lv_event_get_code(e)) {
    case LV_EVENT_COVER_CHECK: lv_event_set_cover_res(e, LV_COVER_RES_COVER); break;
    case LV_EVENT_DRAW_MAIN: draw(e); break;
    default: lv_obj_event_base(&VIEW, e); break;
    }
}

static void say_speed(int64_t now) {
    s_frames++;
    s_busy_us += s_drawn_us;
    if (now - s_said_us < SAY_EVERY_US) return;
    ESP_LOGI(TAG, "%d pictures in %d s, %d ms of painting each", s_frames,
             (int)((now - s_said_us) / 1000000), (int)(s_busy_us / s_frames / 1000));
    s_said_us = now;
    s_busy_us = 0;
    s_frames = 0;
}

static void next_picture(lv_timer_t *t) {
    const int64_t now = esp_timer_get_time();
    const float seconds = (float)(now - s_last_us) / 1e6f;
    s_last_us = now;
    if (screen_covers_face()) return;   // she waits behind the panel
#if ENABLE_VOICE
    s_rig->loudness = (float)voice_output_level() / 100;
#endif
    say_speed(now);
    // The voice, the link and the Wi-Fi share this core: painting leaves it at least a third free.
    const int every = s_slow ? SLOW_FRAME_MS : FRAME_MS, spent = (int)(s_drawn_us * 3 / 2 / 1000);
    s_drawn_us = 0;
    lv_timer_set_period(t, (uint32_t)(spent > every ? spent : every));

    home_frame_t frame;
    home_rig_step(s_rig, seconds);
    home_rig_frame(s_rig, &frame);
    const home_rect_t r = home_paint_frame(s_paint, &frame);
    if (r.x2 < r.x1) return;   // she has gone out: nothing moves in the room
    // Whole squares of the painter's.
    const lv_area_t area = { r.x1 & ~3, r.y1 & ~3, r.x2 | 3, r.y2 | 3 };
    lv_obj_invalidate_area(s_view, &area);
}

static void let_go(void) {
    heap_caps_free(s_rig);
    heap_caps_free(s_paint);
    heap_caps_free(s_wall);
    s_rig = NULL;
    s_paint = NULL;
    s_wall = NULL;
}

bool home_open(lv_obj_t *over) {
    if (home_on()) return true;
    s_rig = heap_caps_calloc(1, sizeof(*s_rig), MALLOC_CAP_SPIRAM);
    s_paint = heap_caps_malloc(home_paint_size(), MALLOC_CAP_SPIRAM);
    s_wall = heap_caps_malloc(WALL_W * WALL_H, MALLOC_CAP_SPIRAM);
    if (!s_rig || !s_paint || !s_wall) {
        ESP_LOGE(TAG, "no memory for her new look");
        let_go();
        return false;
    }
    home_rig_init(s_rig, HOME_MOOD_IDLE);
    home_paint_init(s_paint, s_room);
    home_frame_t frame;
    home_rig_frame(s_rig, &frame);
    home_paint_frame(s_paint, &frame);

    s_view = lv_obj_class_create_obj(&VIEW, lv_obj_get_parent(over));
    lv_obj_class_init_obj(s_view);
    lv_obj_clear_flag(s_view, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
    lv_obj_set_pos(s_view, 0, 0);
    lv_obj_set_size(s_view, HOME_SIDE, HOME_SIDE);
    lv_obj_move_to_index(s_view, (int32_t)lv_obj_get_index(over));
    s_slow = false;
    s_drawn_us = s_busy_us = 0;
    s_frames = 0;
    s_last_us = s_said_us = esp_timer_get_time();
    s_timer = lv_timer_create(next_picture, FRAME_MS, NULL);
    atomic_store(&s_on, true);
    return true;
}

void home_close(void) {
    if (!home_on()) return;
    atomic_store(&s_on, false);
    lv_timer_del(s_timer);
    lv_obj_del(s_view);
    let_go();
}

void home_mood(int mood) { home_rig_mood(s_rig, mood); }

int home_play(int play, int ms) {
    const float seconds = (float)ms / 1000;
    home_rig_play(s_rig, play, seconds);
    return (int)(home_play_seconds(play, seconds) * 1000);
}

void home_rest(void) { home_rig_rest(s_rig); }
void home_slow(bool slow) { s_slow = slow; }

// A paragraph of the wall. Arabic letters are joined first, as a label does it.
static void write_on(lv_obj_t *canvas, int y, const char *text, char *shaped, lv_base_dir_t dir) {
    _lv_txt_ap_proc(text, shaped);
    lv_draw_label_dsc_t ink;
    lv_draw_label_dsc_init(&ink);
    ink.color = lv_color_white();
    ink.font = &lv_font_dejavu_16_persian_hebrew;
    ink.align = LV_TEXT_ALIGN_CENTER;
    ink.bidi_dir = dir;
    lv_canvas_draw_text(canvas, 0, (lv_coord_t)y, WALL_W, &ink, shaped);
}

// LVGL writes it once, white on black, on a canvas that goes away; what is kept is its light.
void home_wall(const char *text) {
    if (!text[0]) {
        home_paint_wall(s_paint, NULL);
        return;
    }
    lv_color_t *sheet = heap_caps_malloc(WALL_W * WALL_H * sizeof(lv_color_t), MALLOC_CAP_SPIRAM);
    char *shaped = heap_caps_malloc(_lv_txt_ap_calc_bytes_cnt(text), MALLOC_CAP_SPIRAM);
    if (!sheet || !shaped) {
        heap_caps_free(sheet);
        heap_caps_free(shaped);
        return;
    }
    lv_obj_t *canvas = lv_canvas_create(lv_layer_sys());
    lv_obj_add_flag(canvas, LV_OBJ_FLAG_HIDDEN);
    lv_canvas_set_buffer(canvas, sheet, WALL_W, WALL_H, LV_IMG_CF_TRUE_COLOR);
    lv_canvas_fill_bg(canvas, lv_color_black(), LV_OPA_COVER);
    // The hour goes left to right on a line of its own: beside Arabic LVGL turns 7:45 into 45:7.
    const char *rest = strchr(text, '\n');
    char hour[12] = "";
    if (rest && rest - text < (int)sizeof(hour)) {
        memcpy(hour, text, (size_t)(rest - text));
        write_on(canvas, 0, hour, shaped, LV_BASE_DIR_LTR);
        text = rest + 1;
    }
    write_on(canvas, hour[0] ? WALL_LINE : 0, text, shaped, LV_BASE_DIR_AUTO);
    lv_obj_del(canvas);
    for (int i = 0; i < WALL_W * WALL_H; i++) s_wall[i] = lv_color_brightness(sheet[i]);
    heap_caps_free(sheet);
    heap_caps_free(shaped);
    const home_wall_t wall = { s_wall, WALL_X, WALL_Y, WALL_W, WALL_H };
    home_paint_wall(s_paint, &wall);
}

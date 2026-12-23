// Sandy's face: native LVGL objects, so blinks and eye moves repaint only the
// changed region. Solid shapes only, never thin hairlines.

#include "sandy_face.h"
#include "sandy_health.h"
#include "config.h"
#include "esp_log.h"
#include "esp_check.h"
#include "esp_lcd_panel_io.h"
#include "esp_lcd_panel_vendor.h"
#include "esp_lcd_panel_ops.h"
#include "esp_timer.h"
#include "esp_random.h"
#include <stdio.h>
#include <stdlib.h>   // atoi for a scene step's ms
#include <string.h>   // strncpy for the status banner
#include "sandy_screen.h"
#include "sandy_screen_text.h"
#include "driver/spi_master.h"
#include "driver/gpio.h"
#include "driver/ledc.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "lvgl.h"
#include <math.h>
#if ENABLE_VOICE
#include "sandy_voice.h"
#endif

static const char *TAG = "face";

// ─── Display + LVGL internals ───
// 5 ms: at 2 ms the priority-22 esp_timer task woke 500×/s.
#define LVGL_TICK_PERIOD_MS     5
#define LVGL_TASK_STACK         6144
#define LVGL_TASK_PRIORITY      5
// DMA buffers must be internal RAM, which voice TLS needs; 20 lines is enough
// for the mostly small repaints.
#define LCD_BUF_LINES           20

static esp_lcd_panel_handle_t s_panel = NULL;
static lv_disp_t             *s_disp  = NULL;
static lv_disp_drv_t          s_drv;
static lv_disp_draw_buf_t     s_draw_buf;
static lv_color_t             s_buf1[TFT_WIDTH * LCD_BUF_LINES];
static lv_color_t             s_buf2[TFT_WIDTH * LCD_BUF_LINES];
static SemaphoreHandle_t      s_mutex;

// ─── Face geometry (240×240) ───
// The app's and the film's Sandy (ios SandyRobot.swift, its 110×172 drawing): the screen is
// her head (the drawing's 90×76 head, its centre at 55,62), scaled 2.6 times. A dark socket
// with a glowing cyan ring, a cyan iris that stays put, a dark pupil that looks around under
// two fixed glints, thin pale brows and a thin cyan mouth.
#define EYE_W       94           // the socket (drawing r 18)
#define EYE_H       94
#define EYE_CY      107          // drawing y 57
#define EYE_DX      55           // drawing x 34 and 76
#define EYE_RING    6            // the socket's cyan ring (drawing 2.5)
#define IRIS_D      78           // drawing r 15
#define PUPIL_W     52           // drawing 20×18
#define PUPIL_H     47
#define GAZE_MAX    21           // the pupil's reach from the centre (drawing 8)
// A child of the socket is placed from inside its ring (LVGL adds the parent's border).
#define PUPIL_X0    ((EYE_W - PUPIL_W) / 2 - EYE_RING)
#define PUPIL_Y0    ((EYE_H - PUPIL_H) / 2 - EYE_RING)
#define GLOSS_D     29           // drawing r 5.5 at -8,-8 from the socket's centre
#define GLOSS2_D    9            // drawing r 1.8 at +6,+7
#define BROW_W      68           // drawing 26×3 at y 33
#define BROW_H      8
#define BROW_DX     62
#define BROW_BASE_Y 45
#define MOUTH_DY    71           // drawing y 89.5, from the screen's centre
#define MOUTH_LINE  8            // the mouth's stroke (drawing 3)
#define HEAD_RADIUS 57           // the head's corners (drawing r 22), drawn on the screen's edge

// ─── Colours ───
#define C_BG        lv_color_hex(0x020810)   // the app's dark head
#define C_CYAN      lv_color_hex(0x00D4FF)   // the app's accent
#define C_SOCKET    lv_color_hex(0x000B1C)
#define C_PUPIL     lv_color_hex(0x000512)
#define C_GLOSS     lv_color_hex(0xFFFFFF)
#define C_BROW      lv_color_hex(0xC8F0FF)   // drawn at 65 %
#define C_WHITE     lv_color_hex(0xFFFFFF)
#define C_BLUSH     lv_color_hex(0xFF7E9B)
#define OPA_MOUTH   140                       // the app's 0.55

#define IR_BLUE     0x00B4E6   // her resting iris, the app's cyan; other moods tint it
#define IR_GREEN    0x21D07A
#define IR_AMBER    0xFFB020
#define IR_RED      0xFF3B30
#define IR_PINK     0xFF5FA0
#define IR_SKY      0x35C6FF

// ─── Face objects ───
static lv_obj_t *s_eye_l, *s_eye_r;          // sclera
static lv_obj_t *s_iris_l, *s_iris_r;        // iris, fixed in the socket
static lv_obj_t *s_pupil_l, *s_pupil_r;      // the pupil: what looks around
static lv_obj_t *s_brow_l, *s_brow_r;
static lv_obj_t *s_mouth_arc;                // smile / frown
static lv_obj_t *s_mouth_bar;                // neutral / flat
static lv_obj_t *s_mouth_o;                  // open (surprised) — and her speaking mouth
static lv_obj_t *s_blush_l, *s_blush_r;

static volatile sandy_mood_t s_mood = MOOD_IDLE;

// ─── Focus: a ring on the screen's edge around her face, the time small under her mouth ───
static lv_obj_t *s_focus_ring;     // the countdown arc, behind her face
static lv_obj_t *s_focus_time;     // mm:ss under her mouth
#define FOCUS_TRACK    0x0A2533    // the ring's track: her dark cyan
#define FOCUS_RING_W   5           // thin, so it stays outside her eyes
#define FOCUS_TIME_DY  88          // the time's centre below the screen's, under the mouth
// A dot for each round he planned, under the time; filled green as each is finished.
#define FOCUS_DOTS_MAX 12          // focus_store caps cycles at 12
#define FOCUS_DOT_D    6
#define FOCUS_DOT_STEP 8           // twelve fit inside the ring that low (94 px)
#define FOCUS_DOTS_DY  102
static lv_obj_t *s_focus_dot[FOCUS_DOTS_MAX];
// What he is focusing on, one line above her brows: written from the link's task under
// s_mutex, drawn by the LVGL task.
#define FOCUS_LABEL_W  140         // inside the ring, from its top down
static lv_obj_t *s_focus_label;
static char      s_focus_label_text[192];   // the server sends at most 40 characters
static bool      s_focus_label_dirty;

// Status banner: written from any task, drawn by the LVGL task.
static lv_obj_t *s_banner;
static char      s_banner_text[32];   // the longest, "UPDATING - DO NOT UNPLUG", is 24
static bool      s_banner_dirty;

// What she is busy with (radio, the browser, background jobs): one line at a time in a dark
// pill with her cyan rim above her brows, the next every BUSY_TURN_MS. Written from the link's
// task under s_mutex, drawn by the LVGL task.
#define BUSY_TURN_MS   4000
#define BUSY_W         150         // inside her head's round corners that high
#define BUSY_Y         10
static lv_obj_t *s_busy;
static char      s_busy_text[FACE_BUSY_LINES][128];   // the server sends at most 32 characters
static int       s_busy_n;
static bool      s_busy_dirty;

// ─── Her small moves between tasks (`idle`, features/idle_life) ───
// The server picks a move every few minutes and names it; she plays it here by herself, a frame
// every LIFE_TICK_MS, with blink, drift and breathing waiting until it ends. A line with it
// shows in the busy pill (when no busy line is up) for the beat's `ms`.
typedef enum { LIFE_NONE, LIFE_LOOK_AROUND, LIFE_WINK, LIFE_YAWN, LIFE_STRETCH, LIFE_HUM,
               LIFE_SNEEZE, LIFE_HICCUP, LIFE_FLY, LIFE_GIGGLE, LIFE_DIZZY, LIFE_PEEK,
               LIFE_LOOK_DOOR, LIFE_WELCOME, LIFE_BOUNCE, LIFE_PARTY, LIFE_CRESCENT,
               LIFE_THINK, LIFE_STARTLE, LIFE_SHY, LIFE_SIDE_EYE, LIFE_SIGH, LIFE_PEEKABOO,
               LIFE_SHIVER, LIFE_NOD_OFF, LIFE_CROSS_EYED, LIFE_BUBBLE, LIFE_DANCE, LIFE_STARE,
               LIFE_WONDER, LIFE_NOD, LIFE_BLANKET, LIFE_SLEEP } life_t;
// Over the radio the server sends a hum every minute, each one longer than the gap, so she hums
// all through the station; a hum lasts its beat's `ms`, never longer than this.
#define LIFE_HUM_MAX_MS    120000
// A beat's `ms` is how long the server wants it (0: the move once). A move that can go on (S)
// plays that long, up to `max`; one with an end (R) plays again until the time is up, at most
// `max` in all. So the server's eight seconds are a short scene, not a two-second blip.
static const struct { const char *name; life_t move; uint16_t ms; uint32_t max; char kind; } LIFE_MOVES[] = {
    {"look_around", LIFE_LOOK_AROUND, 2800,  8400, 'R'}, {"wink",      LIFE_WINK,      1200,   2400, 'R'},
    {"yawn",        LIFE_YAWN,        3000,  3000, 'R'}, {"stretch",   LIFE_STRETCH,   2400,   2400, 'R'},
    {"hum",         LIFE_HUM,         5000, LIFE_HUM_MAX_MS, 'S'}, {"sneeze",   LIFE_SNEEZE,    2200,   4400, 'R'},
    {"hiccup",      LIFE_HICCUP,      2700,  8100, 'R'}, {"fly",       LIFE_FLY,       4000,  20000, 'S'},
    {"giggle",      LIFE_GIGGLE,      2000,  8000, 'S'}, {"dizzy",     LIFE_DIZZY,     3000,   6000, 'R'},
    {"peek",        LIFE_PEEK,        3000,  3000, 'R'}, {"look_door", LIFE_LOOK_DOOR, 3000,   6000, 'R'},
    {"welcome",     LIFE_WELCOME,     3000,  3000, 'R'}, {"bounce",    LIFE_BOUNCE,    2000,   4000, 'R'},
    {"party",       LIFE_PARTY,       4500, 12000, 'S'}, {"crescent",  LIFE_CRESCENT,  5000,  10000, 'S'},
    {"think",       LIFE_THINK,       2800,  2800, 'R'}, {"startle",   LIFE_STARTLE,   1600,   1600, 'R'},
    {"shy",         LIFE_SHY,         2600,  2600, 'R'}, {"side_eye",  LIFE_SIDE_EYE,  2600,   5200, 'R'},
    {"sigh",        LIFE_SIGH,        2600,  2600, 'R'}, {"peekaboo",  LIFE_PEEKABOO,  2200,   6600, 'R'},
    {"shiver",      LIFE_SHIVER,      1800,  6000, 'S'}, {"nod_off",   LIFE_NOD_OFF,   3600,   3600, 'R'},
    {"cross_eyed",  LIFE_CROSS_EYED,  2600,  5200, 'R'}, {"bubble",    LIFE_BUBBLE,    3600,  10800, 'R'},
    {"dance",       LIFE_DANCE,       3600, 15000, 'S'}, {"stare",     LIFE_STARE,     3000,   3000, 'R'},
    {"wonder",      LIFE_WONDER,      2800,  8000, 'S'}, {"nod",       LIFE_NOD,       2200,   4400, 'R'},
    {"blanket",     LIFE_BLANKET,     6000, 20000, 'S'}, {"sleep",     LIFE_SLEEP,     3500,   3500, 'R'},
};
#define LIFE_TICK_MS       40
#define LIFE_LINE_MIN_MS   2000
#define LIFE_LINE_MAX_MS   15000
// Woken from a doze for a move, she dozes off again this long after it, not the full
// FACE_SLEEP_AFTER_MS. Longer than the server's gap between moves by day, so her moves, not her
// sleepy face, are what he sees; in his quiet hours no move comes and she dozes.
#define LIFE_DOZE_AGAIN_MS 180000
// A scene: moves the server joins with "+" ("sigh+look_around+fly:14000"), one after another,
// each for its own ":ms" (or once). At most this many.
#define LIFE_CHAIN_MAX     6
// Between the server's beats (a minute apart) she keeps going by herself (0.13.19): the beat's
// `fill` names moves she may play, a short rest (`gap`, from LIFE_FILL_GAP_MIN_MS) after each, one
// at random for LIFE_FILL_MS, never the same twice running, until `for` runs out (at most
// LIFE_FILL_FOR_MAX_MS, so a server or robot gone quiet never leaves her moving for ever).
#define LIFE_FILL_MAX         16
#define LIFE_FILL_MS          6000
#define LIFE_FILL_GAP_MIN_MS  800
#define LIFE_FILL_FOR_MAX_MS  180000
#define LIFE_HUM_BLINK_MS  4200
#define CONFETTI_N         10
#define BLANKET_H          (TFT_HEIGHT / 2 - 25)   // from her chin to just under her eyes
static life_t    s_life_pending = LIFE_NONE;   // from the link's task, under s_mutex
static int       s_life_pending_ms;
static bool      s_life_pending_talk;          // sent by her answer in a chat or a call
static life_t    s_chain_pending[LIFE_CHAIN_MAX];
static int       s_chain_pending_ms[LIFE_CHAIN_MAX];
static int       s_chain_pending_n;
static bool      s_life_stop;                  // "still": the move under way ends (under s_mutex)
static life_t    s_fill_pending[LIFE_FILL_MAX];  // a beat's fill, from the link's task, under s_mutex
static int       s_fill_pending_n, s_fill_pending_gap, s_fill_pending_for;
static bool      s_fill_pending_set;
static bool      s_fill_stop;                  // "still": the fill ends too (under s_mutex)
static life_t    s_fill[LIFE_FILL_MAX];        // the fill in force (LVGL task only)
static int       s_fill_n, s_fill_gap_ms;
static int64_t   s_fill_until_ms, s_fill_next_ms;
static life_t    s_fill_last = LIFE_NONE;
static char      s_glance_pending[128];        // the server sends at most 32 characters
static life_t    s_life = LIFE_NONE;           // the move playing (LVGL task only)
static int64_t   s_life_start_ms;
static int       s_life_dur;
static int       s_life_phase;                 // a move's step, so a one-off change runs once
static int       s_life_reps;                  // times the move plays again before it ends
static bool      s_life_talk;                  // her answer's move: it may play over a call
static life_t    s_chain[LIFE_CHAIN_MAX];      // the scene's moves still to come
static int       s_chain_ms[LIFE_CHAIN_MAX];
static int       s_chain_n, s_chain_at;
static volatile bool s_life_on;                // a move plays: blink, drift and breathing wait
static char      s_glance_text[128];
static int64_t   s_glance_until_ms;
static bool      s_glance_dirty;
static lv_obj_t *s_fly;                        // the fly she chases
static lv_obj_t *s_bubble;                     // the bubble she blows
static lv_obj_t *s_blanket;                    // the blanket she wraps herself in when cold
static bool      s_sleep_asked;                // «good night» on a call: asleep once it ends
static lv_obj_t *s_confetti[CONFETTI_N];
static int16_t   s_confetti_x[CONFETTI_N], s_confetti_v[CONFETTI_N];
static lv_obj_t *s_moon, *s_moon_cut, *s_star; // a crescent and a star, low on her left cheek
static volatile int     s_focus_phase = 0;       // 0 off, 1 focus, 2 break
static volatile int     s_focus_remaining = 0;   // seconds, as last told by the cloud
static volatile int     s_focus_total = 0;       // seconds in the current phase
static volatile int     s_focus_rounds = 0;      // rounds he planned (0: an older server)
static volatile int     s_focus_done = 0;        // rounds finished
static _Atomic int64_t s_focus_set_ms = 0;       // when we received the above (local ms)
static int64_t s_next_glance_ms = 0;             // her next look at the ring (LVGL task only)

static int16_t  s_eye_target_h = EYE_H;
static _Atomic int64_t s_last_active_ms;  // last interaction, for the sleep timer

// ── Stuck-face watchdog (see face_set_session_active) ──
// Transient expressions (curious, focused, talking-happy) only make sense during
// a conversation; other moods may stay.
static _Atomic int64_t s_mood_set_ms;     // when the current expression started
static volatile bool    s_session_live;   // a voice session is genuinely open
static volatile bool    s_mood_from_app;  // owner's choice; the watchdog leaves it

// App moods last half an hour.
#define FACE_APP_MOOD_TTL_MS (30 * 60 * 1000)

// Well past a normal wake-word-to-session gap, even on a slow network.
#define FACE_STUCK_AFTER_MS 6000

static bool mood_is_transient(sandy_mood_t m) {
    return m == MOOD_CURIOUS || m == MOOD_FOCUSED || m == MOOD_HAPPY || m == MOOD_LISTENING;
}

// ─── Mood → look ───
typedef enum { MO_NEUTRAL, MO_SMILE, MO_BIG_SMILE, MO_FROWN, MO_OPEN, MO_FLAT, MO_SMIRK } mouth_t;
static mouth_t s_look_mouth = MO_NEUTRAL;
static void show_mouth(mouth_t m);

typedef struct {
    uint8_t  openness;   // 30-100 → eye height
    int16_t  brow_deg;   // inner-end tilt; + angry, - sad
    int8_t   brow_dy;    // - raised, + lowered
    mouth_t  mouth;
    uint32_t iris;
    bool     blush;
} look_t;

static const look_t LOOKS[MOOD_COUNT] = {
    [MOOD_IDLE]         = {100,   0,   0, MO_NEUTRAL,   IR_BLUE,  false},
    [MOOD_HAPPY]        = {100, -10,  -2, MO_SMILE,     IR_GREEN, true },
    [MOOD_CURIOUS]      = {100,  -8,  -6, MO_SMILE,     IR_AMBER, false},
    [MOOD_SAD]          = { 85, -16,  -2, MO_FROWN,     IR_SKY,   false},
    [MOOD_ALERT]        = {100,  -6, -10, MO_OPEN,      IR_RED,   false},
    [MOOD_SURPRISED]    = {100,  -6, -12, MO_OPEN,      IR_SKY,   false},
    [MOOD_BIG_HAPPY]    = {100, -12,  -3, MO_BIG_SMILE, IR_GREEN, true },
    [MOOD_FOCUSED]      = { 72,  12,   5, MO_FLAT,      IR_BLUE,  false},
    [MOOD_BORED]        = { 55,   4,   6, MO_NEUTRAL,   IR_SKY,   false},
    [MOOD_EXCITED]      = {100, -12,  -5, MO_BIG_SMILE, IR_GREEN, true },
    [MOOD_LOVE]         = {100,  -8,  -3, MO_SMILE,     IR_PINK,  true },
    [MOOD_ANGRY]        = { 90,  20,   4, MO_FLAT,      IR_RED,   false},
    [MOOD_CONFUSED]     = {100, -10,  -4, MO_SMIRK,     IR_AMBER, false},
    [MOOD_THINKING]     = { 80,   8,   0, MO_NEUTRAL,   IR_AMBER, false},
    [MOOD_SLEEPY]       = { 40,   2,   6, MO_NEUTRAL,   IR_SKY,   false},
    [MOOD_SHY]          = {100,  -8,  -2, MO_SMILE,     IR_PINK,  true },
    [MOOD_PROUD]        = {100, -10,  -4, MO_SMIRK,     IR_BLUE,  false},
    [MOOD_WORRIED]      = { 90, -14,  -2, MO_FROWN,     IR_SKY,   false},
    [MOOD_PLAYFUL]      = {100, -12,  -4, MO_BIG_SMILE, IR_GREEN, true },
    [MOOD_CALM]         = { 88,   0,   0, MO_NEUTRAL,   IR_BLUE,  false},
    [MOOD_GRUMPY]       = { 70,  16,   5, MO_FROWN,     IR_RED,   false},
    [MOOD_HOPEFUL]      = {100,  -8,  -5, MO_SMILE,     IR_BLUE,  false},
    [MOOD_GRATEFUL]     = {100,  -8,  -3, MO_SMILE,     IR_GREEN, true },
    [MOOD_DISAPPOINTED] = { 88, -10,   0, MO_FROWN,     IR_SKY,   false},
    [MOOD_SILLY]        = {100, -12,  -5, MO_BIG_SMILE, IR_GREEN, true },
    [MOOD_LISTENING]    = {100,  -4,  -6, MO_NEUTRAL,   IR_BLUE,  false},
};

// ─── LVGL flush plumbing ───
static bool _on_flush_ready(esp_lcd_panel_io_handle_t io,
                             esp_lcd_panel_io_event_data_t *edata, void *user_ctx) {
    lv_disp_flush_ready((lv_disp_drv_t *)user_ctx);
    return false;
}
static void _flush_cb(lv_disp_drv_t *drv, const lv_area_t *area, lv_color_t *map) {
    // A failed SPI queue never signals ready and would freeze LVGL; signal now.
    if (esp_lcd_panel_draw_bitmap(s_panel, area->x1, area->y1, area->x2 + 1, area->y2 + 1,
                                  map) != ESP_OK) {
        lv_disp_flush_ready(drv);
    }
}
static void _tick_cb(void *arg) { lv_tick_inc(LVGL_TICK_PERIOD_MS); }

static void _lvgl_task(void *arg) {
    health_watch();
    for (;;) {
        health_feed();
        if (xSemaphoreTake(s_mutex, pdMS_TO_TICKS(10)) == pdTRUE) {
            uint32_t ms = lv_timer_handler();
            xSemaphoreGive(s_mutex);
            // At a 100 Hz tick, short delays round to 0 and only yield; always sleep a tick.
            TickType_t t = pdMS_TO_TICKS(ms > 50 ? 50 : ms);
            vTaskDelay(t ? t : 1);
        } else {
            vTaskDelay(pdMS_TO_TICKS(10));
        }
    }
}

// ─── Small style helpers ───
static void style_circle(lv_obj_t *o, int d, lv_color_t c) {
    lv_obj_set_size(o, d, d);
    lv_obj_set_style_radius(o, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_color(o, c, 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(o, 0, 0);
    lv_obj_set_style_pad_all(o, 0, 0);
    lv_obj_clear_flag(o, LV_OBJ_FLAG_SCROLLABLE);
}

// The app's iris is a radial glow, light at the upper left; LVGL 8 draws only straight
// gradients, so it is light at the top and deep at the bottom, in the mood's colour.
static void iris_set_color(lv_obj_t *iris, uint32_t rgb) {
    const lv_color_t c = lv_color_hex(rgb);
    lv_obj_set_style_bg_color(iris, lv_color_mix(C_WHITE, c, 100), 0);
    lv_obj_set_style_bg_grad_color(iris, lv_color_mix(lv_color_hex(0x000000), c, 110), 0);
    lv_obj_set_style_bg_grad_dir(iris, LV_GRAD_DIR_VER, 0);
}

// ─── Eye blink / openness (height only → partial repaint) ───
static void eye_h_cb(void *obj, int32_t h) {
    lv_obj_t *e = (lv_obj_t *)obj;
    lv_obj_set_height(e, h);
    lv_obj_set_y(e, EYE_CY - h / 2);
}

static void anim_eye_h_delayed(lv_obj_t *e, int32_t from, int32_t to, uint16_t t,
                               uint16_t playback, uint32_t delay) {
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_delay(&a, delay);
    lv_anim_set_var(&a, e);
    lv_anim_set_exec_cb(&a, eye_h_cb);
    lv_anim_set_values(&a, from, to);
    lv_anim_set_time(&a, t);
    lv_anim_set_playback_time(&a, playback);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_in_out);
    lv_anim_start(&a);
}

static void anim_eye_h(lv_obj_t *e, int32_t from, int32_t to, uint16_t t, uint16_t playback) {
    anim_eye_h_delayed(e, from, to, t, playback, 0);
}

// Slightly irregular blinks, sometimes double; none while asleep.
static void blink_timer_cb(lv_timer_t *t) {
    if (s_life_on) {   // a move moves her eyes itself
        lv_timer_set_period(t, 1500);
        return;
    }
    if (s_mood == MOOD_SLEEPY) {
        lv_timer_set_period(t, 3000);
        return;
    }
    int h = s_eye_target_h;
    uint16_t speed = 70 + (uint16_t)(esp_random() % 45);
    if (s_mood == MOOD_LISTENING) {
        // Listening: a slow single blink, far apart; the gaze stays ahead.
        anim_eye_h(s_eye_l, h, 8, 2 * speed, 2 * speed);
        anim_eye_h(s_eye_r, h, 8, 2 * speed, 2 * speed);
        lv_timer_set_period(t, 5000 + (esp_random() % 3000));
        return;
    }
    anim_eye_h(s_eye_l, h, 8, speed, speed);
    anim_eye_h(s_eye_r, h, 8, speed, speed);
    if (esp_random() % 100 < 15) {   // a double blink, now and then
        uint32_t gap = 2u * speed + 70;
        anim_eye_h_delayed(s_eye_l, h, 8, speed, speed, gap);
        anim_eye_h_delayed(s_eye_r, h, 8, speed, speed, gap);
    }
    lv_timer_set_period(t, 2200 + (esp_random() % 2600));
}

// ─── Breathing ───
// The face rises and falls 2 px via translate, so it never fights blink or glance.
// Deeper when asleep; still during a call.
static void breathe_timer_cb(lv_timer_t *t) {
    (void)t;
    static int last = 99;
    int off = 0;
    if (s_life_on) {   // a move shifts her face itself; repaint once it ends
        last = 99;
        return;
    }
    if (!s_session_live) {
        const bool asleep = (s_mood == MOOD_SLEEPY);
        const float period = asleep ? 6500.0f : 4200.0f;
        const float depth  = asleep ? 3.0f : 2.0f;
        float ph = (float)(esp_timer_get_time() / 1000 % (int64_t)period) / period;
        off = (int)lroundf(depth * sinf(2.0f * (float)M_PI * ph));
    }
    if (off == last) return;       // repaint only when a pixel actually moves
    last = off;
    lv_obj_t *parts[] = { s_eye_l, s_eye_r, s_brow_l, s_brow_r };
    for (size_t i = 0; i < sizeof(parts) / sizeof(parts[0]); i++) {
        lv_obj_set_style_translate_y(parts[i], off, 0);
    }
}

// Seconds left in the phase: counted down locally between cloud updates.
static int focus_remaining_now(int64_t now_ms) {
    int remaining = s_focus_remaining - (int)((now_ms - s_focus_set_ms) / 1000);
    return remaining < 0 ? 0 : remaining;
}

// Where her pupil goes to look at the ring's moving end: the arc starts at the top and runs
// clockwise for the share of the phase that is left.
static void focus_ring_tip(int64_t now_ms, int *dx, int *dy) {
    int total = s_focus_total > 0 ? s_focus_total : 1;
    float left = (float)focus_remaining_now(now_ms) / (float)total;
    if (left > 1.0f) left = 1.0f;
    float a = 2.0f * (float)M_PI * left;
    *dx = (int)lroundf(GAZE_MAX * sinf(a));
    *dy = (int)lroundf(-GAZE_MAX * cosf(a));
}

// ─── Idle eye drift ───
static void set_x_cb(void *o, int32_t v) { lv_obj_set_x((lv_obj_t *)o, (lv_coord_t)v); }
static void set_y_cb(void *o, int32_t v) { lv_obj_set_y((lv_obj_t *)o, (lv_coord_t)v); }

static void anim_axis(lv_obj_t *o, lv_anim_exec_xcb_t cb, int32_t from, int32_t to, uint16_t t) {
    lv_anim_t a;
    lv_anim_init(&a);
    lv_anim_set_var(&a, o);
    lv_anim_set_exec_cb(&a, cb);
    lv_anim_set_values(&a, from, to);
    lv_anim_set_time(&a, t);
    lv_anim_set_path_cb(&a, lv_anim_path_ease_in_out);
    lv_anim_start(&a);
}

static void drift_timer_cb(lv_timer_t *t) {
    if (s_life_on) {   // a move points her eyes itself
        lv_timer_set_period(t, 800);
        return;
    }
    // The pupil moves, the iris and the glints stay (the app's way).
    int dx = 10 - (int)(esp_random() % 21);   // -10..+10
    int dy = 6 - (int)(esp_random() % 13);    // -6..+6
    // Thinking looks up and aside, and holds longer.
    if (s_mood == MOOD_THINKING) {
        dx = 12 + (int)(esp_random() % 5);
        dy = -14 - (int)(esp_random() % 3);
    }
    // Listening looks straight ahead and stays there.
    if (s_mood == MOOD_LISTENING) dx = dy = 0;
    // In a focus session she glances at the ring now and then, and holds it a moment.
    int hold = 900 + (int)(esp_random() % 1400);
    int64_t now = esp_timer_get_time() / 1000;
    if (s_focus_phase != 0 && !s_session_live && s_mood != MOOD_LISTENING &&
        now >= s_next_glance_ms) {
        focus_ring_tip(now, &dx, &dy);
        hold = 1600;
        s_next_glance_ms = now + 20000 + (int64_t)(esp_random() % 20000);   // 20-40 s
    }
    if (dx > GAZE_MAX) dx = GAZE_MAX;
    if (dx < -GAZE_MAX) dx = -GAZE_MAX;
    if (dy > GAZE_MAX) dy = GAZE_MAX;
    if (dy < -GAZE_MAX) dy = -GAZE_MAX;
    int px = PUPIL_X0 + dx;
    int py = PUPIL_Y0 + dy;
    anim_axis(s_pupil_l, set_x_cb, lv_obj_get_x(s_pupil_l), px, 380);
    anim_axis(s_pupil_l, set_y_cb, lv_obj_get_y(s_pupil_l), py, 380);
    anim_axis(s_pupil_r, set_x_cb, lv_obj_get_x(s_pupil_r), px, 380);
    anim_axis(s_pupil_r, set_y_cb, lv_obj_get_y(s_pupil_r), py, 380);
    lv_timer_set_period(t, (uint32_t)hold);
}

// ─── Apply a mood ───
static void apply_look(sandy_mood_t mood) {
    if (mood >= MOOD_COUNT) mood = MOOD_IDLE;
    const look_t *l = &LOOKS[mood];

    s_eye_target_h = EYE_H * l->openness / 100;
    anim_eye_h(s_eye_l, lv_obj_get_height(s_eye_l), s_eye_target_h, 220, 0);
    anim_eye_h(s_eye_r, lv_obj_get_height(s_eye_r), s_eye_target_h, 220, 0);

    iris_set_color(s_iris_l, l->iris);
    iris_set_color(s_iris_r, l->iris);

    // Brows: shift the whole brow and tilt the inner end.
    int by = BROW_BASE_Y + l->brow_dy;
    lv_obj_set_y(s_brow_l, by);
    lv_obj_set_y(s_brow_r, by);
    lv_obj_set_style_transform_angle(s_brow_l,  l->brow_deg * 10, 0);
    lv_obj_set_style_transform_angle(s_brow_r, -l->brow_deg * 10, 0);

    s_look_mouth = l->mouth;
    show_mouth(l->mouth);

    if (l->blush) {
        lv_obj_clear_flag(s_blush_l, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_blush_r, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(s_blush_l, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_blush_r, LV_OBJ_FLAG_HIDDEN);
    }
}

static void show_mouth(mouth_t m) {
    lv_obj_add_flag(s_mouth_arc, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_mouth_bar, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_mouth_o,   LV_OBJ_FLAG_HIDDEN);
    switch (m) {
    // The app's smile is a shallow curve 78 px wide dipping 10 px (drawing 40,88 to 70,88
    // through 55,96): an arc of radius 78 around the screen's centre. Its frown, 68 wide,
    // is an arc of radius 60 around a point 128 px lower.
    case MO_SMILE:
        lv_obj_clear_flag(s_mouth_arc, LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_size(s_mouth_arc, 2 * 78 + MOUTH_LINE, 2 * 78 + MOUTH_LINE);
        lv_arc_set_angles(s_mouth_arc, 60, 120);           // bottom arc = smile
        lv_obj_align(s_mouth_arc, LV_ALIGN_CENTER, 0, 0);
        break;
    case MO_BIG_SMILE:
        lv_obj_clear_flag(s_mouth_arc, LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_size(s_mouth_arc, 2 * 78 + MOUTH_LINE, 2 * 78 + MOUTH_LINE);
        lv_arc_set_angles(s_mouth_arc, 50, 130);
        lv_obj_align(s_mouth_arc, LV_ALIGN_CENTER, 0, 0);
        break;
    case MO_FROWN:
        lv_obj_clear_flag(s_mouth_arc, LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_size(s_mouth_arc, 2 * 60 + MOUTH_LINE, 2 * 60 + MOUTH_LINE);
        lv_arc_set_angles(s_mouth_arc, 236, 304);          // top arc = frown
        lv_obj_align(s_mouth_arc, LV_ALIGN_CENTER, 0, 128);
        break;
    case MO_OPEN:
        lv_obj_set_size(s_mouth_o, 59, 31);                // the app's surprised mouth
        lv_obj_align(s_mouth_o, LV_ALIGN_CENTER, 0, MOUTH_DY);
        lv_obj_clear_flag(s_mouth_o, LV_OBJ_FLAG_HIDDEN);
        break;
    case MO_SMIRK:
        lv_obj_clear_flag(s_mouth_bar, LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_style_transform_angle(s_mouth_bar, 120, 0);   // 12° tilt
        lv_obj_set_width(s_mouth_bar, 78);
        break;
    case MO_FLAT:
        lv_obj_clear_flag(s_mouth_bar, LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_style_transform_angle(s_mouth_bar, 0, 0);
        lv_obj_set_width(s_mouth_bar, 64);
        break;
    case MO_NEUTRAL:
    default:
        lv_obj_clear_flag(s_mouth_bar, LV_OBJ_FLAG_HIDDEN);
        lv_obj_set_style_transform_angle(s_mouth_bar, 0, 0);
        lv_obj_set_width(s_mouth_bar, 78);
        break;
    }
    lv_obj_align(s_mouth_bar, LV_ALIGN_CENTER, 0, MOUTH_DY);
}

// ─── Lip sync ───
// While the speaker plays, the mouth is the app's: a dark pill with a cyan rim, taller and a
// little narrower as she gets louder (20 Hz).
static void lipsync_timer_cb(lv_timer_t *t) {
    (void)t;
#if ENABLE_VOICE
    int lvl = voice_output_level();
#else
    int lvl = 0;
#endif
    static bool open;
    static int  shown_h;
    if (lvl > 6) {
        if (lvl > 100) lvl = 100;
        int h = 8 + lvl * 34 / 100;                // 8..42 px (drawing 3..16)
        if (!open) {
            open = true;
            lv_obj_add_flag(s_mouth_arc, LV_OBJ_FLAG_HIDDEN);
            lv_obj_add_flag(s_mouth_bar, LV_OBJ_FLAG_HIDDEN);
            lv_obj_clear_flag(s_mouth_o, LV_OBJ_FLAG_HIDDEN);
        }
        // Ease toward the target to avoid flicker.
        h = shown_h ? (shown_h + h) / 2 : h;
        if (h != shown_h) {
            shown_h = h;
            lv_obj_set_size(s_mouth_o, 68 - (h - 8) * 13 / 34, h);   // 68..55 px wide
            lv_obj_align(s_mouth_o, LV_ALIGN_CENTER, 0, MOUTH_DY);
        }
    } else if (open) {
        open = false;
        shown_h = 0;
        show_mouth(s_look_mouth);
    }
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

static void mood_timer_cb(lv_timer_t *t) {
    (void)t;
    static int last = -1;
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
    backlight_step();
}

// Every half second: a transient face with no session is dropped, whatever
// failed to clear it.
static void stuck_face_timer_cb(lv_timer_t *t) {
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

static void screen_timer_cb(lv_timer_t *t) {
    (void)t;
    screen_lvgl_tick();
}

// LVGL task: the busy pill, turning to the next line every BUSY_TURN_MS. A focus session's
// label owns the line above her brows while it shows, so the pill waits under it.
static void busy_timer_cb(lv_timer_t *t) {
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

// ─── Her small moves: the engine (LVGL task) ───
static void life_pupils(int dx, int dy) {
    if (dx > GAZE_MAX) dx = GAZE_MAX;
    if (dx < -GAZE_MAX) dx = -GAZE_MAX;
    if (dy > GAZE_MAX) dy = GAZE_MAX;
    if (dy < -GAZE_MAX) dy = -GAZE_MAX;
    lv_obj_set_pos(s_pupil_l, PUPIL_X0 + dx, PUPIL_Y0 + dy);
    lv_obj_set_pos(s_pupil_r, PUPIL_X0 + dx, PUPIL_Y0 + dy);
}

// Each eye its own way (crossed eyes).
static void life_pupils2(int dxl, int dyl, int dxr, int dyr) {
    lv_obj_set_pos(s_pupil_l, PUPIL_X0 + dxl, PUPIL_Y0 + dyl);
    lv_obj_set_pos(s_pupil_r, PUPIL_X0 + dxr, PUPIL_Y0 + dyr);
}

static void life_eyes(int pct_l, int pct_r) {
    eye_h_cb(s_eye_l, pct_l < 9 * 100 / EYE_H ? 8 : EYE_H * pct_l / 100);
    eye_h_cb(s_eye_r, pct_r < 9 * 100 / EYE_H ? 8 : EYE_H * pct_r / 100);
}

static void life_brows(int dy) {
    lv_obj_set_y(s_brow_l, BROW_BASE_Y + dy);
    lv_obj_set_y(s_brow_r, BROW_BASE_Y + dy);
}

// Her whole face moves together (a hop, a sway), by translate, so nothing is re-laid out.
static void life_shift(int dx, int dy) {
    lv_obj_t *parts[] = { s_eye_l, s_eye_r, s_brow_l, s_brow_r, s_mouth_arc, s_mouth_bar,
                          s_mouth_o, s_blush_l, s_blush_r };
    for (size_t i = 0; i < sizeof(parts) / sizeof(parts[0]); i++) {
        // Setting a style redraws, even to the same value.
        if (lv_obj_get_style_translate_x(parts[i], 0) == dx &&
            lv_obj_get_style_translate_y(parts[i], 0) == dy) continue;
        lv_obj_set_style_translate_x(parts[i], dx, 0);
        lv_obj_set_style_translate_y(parts[i], dy, 0);
    }
}

static void life_blush(bool on) {
    if (on) {
        lv_obj_clear_flag(s_blush_l, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_blush_r, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(s_blush_l, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_blush_r, LV_OBJ_FLAG_HIDDEN);
    }
}

// A move's step changed since the last frame: its one-off changes run on that frame only.
static bool life_step(int phase) {
    if (phase == s_life_phase) return false;
    s_life_phase = phase;
    return true;
}

static float life_sin(int el, int period) {
    return sinf(2.0f * (float)M_PI * (float)(el % period) / (float)period);
}

// Back to her face as it was: everything a move touched, and the look of her mood.
static void life_end(void) {
    if (s_life == LIFE_NONE) return;
    s_life = LIFE_NONE;
    s_life_on = false;
    life_shift(0, 0);
    life_pupils(0, 0);
    lv_obj_add_flag(s_fly, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_bubble, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_blanket, LV_OBJ_FLAG_HIDDEN);
    for (int i = 0; i < CONFETTI_N; i++) lv_obj_add_flag(s_confetti[i], LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_moon, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_moon_cut, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_star, LV_OBJ_FLAG_HIDDEN);
    if (!s_session_live) apply_look(s_mood);   // a call's own face is the call's
}

// Whether a move may start now: never over a call (but his welcome home, or a move of her answer),
// the app's mood, a focus session or one of her reactions.
static bool life_allowed(life_t move, bool talk) {
    if (s_mood_from_app || s_focus_phase != 0) return false;
    if (talk) return true;   // her answer's move: in the chat or over the call it belongs to
    if (s_session_live) return move == LIFE_WELCOME;
    return s_mood == MOOD_IDLE || s_mood == MOOD_SLEEPY;
}

// One move of a beat or a scene, `ms` long as LIFE_MOVES allows (0: once).
static void life_play(life_t move, int ms, int64_t now) {
    int base = 3000, max = 3000;
    char kind = 'R';
    for (size_t i = 0; i < sizeof(LIFE_MOVES) / sizeof(LIFE_MOVES[0]); i++) {
        if (LIFE_MOVES[i].move == move) {
            base = LIFE_MOVES[i].ms;
            max = (int)LIFE_MOVES[i].max;
            kind = LIFE_MOVES[i].kind;
        }
    }
    if (ms > max) ms = max;
    s_life_dur = base;
    s_life_reps = 0;
    if (kind == 'S' && ms > base) s_life_dur = ms;
    if (kind == 'R' && ms >= 2 * base) s_life_reps = ms / base - 1;
    if (!s_session_live) apply_look(MOOD_IDLE);   // every move starts from her resting face
    // Her eyes are the move's now: whatever blink, glance or eye change was under way stops,
    // and they open at once (woken from a doze, she is up straight away).
    lv_anim_del(s_eye_l, NULL);
    lv_anim_del(s_eye_r, NULL);
    lv_anim_del(s_pupil_l, NULL);
    lv_anim_del(s_pupil_r, NULL);
    if (!s_session_live) life_eyes(100, 100);
    s_life = move;
    s_life_start_ms = now;
    s_life_phase = -1;
    s_life_on = true;
}

// A beat: `line_ms` for its line in the pill, `move_ms` for the move (or the scene's first).
static void life_start(life_t move, int line_ms, int move_ms, bool talk, int64_t now) {
    life_end();
    s_chain_n = s_chain_at = 0;
    if (!life_allowed(move, talk)) {
        ESP_LOGI(TAG, "idle move %d skipped: she is not idle", (int)move);
        return;
    }
    if (s_glance_pending[0]) {
        if (line_ms < LIFE_LINE_MIN_MS) line_ms = LIFE_LINE_MIN_MS;
        if (line_ms > LIFE_LINE_MAX_MS) line_ms = LIFE_LINE_MAX_MS;
        memcpy(s_glance_text, s_glance_pending, sizeof(s_glance_text));
        s_glance_until_ms = now + line_ms;
        s_glance_dirty = true;
    }
    if (s_mood == MOOD_SLEEPY) {   // the move wakes her
        s_mood = MOOD_IDLE;
        g_current_mood = MOOD_IDLE;
    }
    int64_t doze = now - FACE_SLEEP_AFTER_MS + LIFE_DOZE_AGAIN_MS;
    if (s_last_active_ms < doze) s_last_active_ms = doze;
    s_life_talk = talk;
    life_play(move, move_ms, now);
    // The pill's line is up while she peeks at it, however long the line shows.
    if (move == LIFE_PEEK && s_glance_pending[0] && line_ms > s_life_dur) s_life_dur = line_ms;
}

// The move under way is over: again (R), the scene's next move, or the end.
static void life_next(int64_t now) {
    if (s_life_reps > 0) {
        s_life_reps--;
        life_t move = s_life;
        int dur = s_life_dur;
        life_end();
        life_play(move, 0, now);
        s_life_dur = dur;
        return;
    }
    if (s_chain_at < s_chain_n) {
        life_t move = s_chain[s_chain_at];
        int ms = s_chain_ms[s_chain_at++];
        life_end();
        life_play(move, ms, now);
        return;
    }
    const bool slept = s_life == LIFE_SLEEP;
    life_end();
    if (slept) {   // she stays asleep: on a call, once it ends
        if (s_session_live) {
            s_sleep_asked = true;
        } else {
            s_mood = MOOD_SLEEPY;
            g_current_mood = MOOD_SLEEPY;
            apply_look(MOOD_SLEEPY);
        }
    }
}

// Nothing plays: after a short rest, one of the fill's moves, while the fill holds. A move she may
// not play now (a call, the app's mood, a focus) waits for the next rest.
static void life_fill_next(int64_t now) {
    if (s_fill_n == 0 || now >= s_fill_until_ms) return;
    if (s_fill_next_ms == 0) {
        s_fill_next_ms = now + s_fill_gap_ms / 2 + (int64_t)(esp_random() % (uint32_t)(s_fill_gap_ms + 1));
        return;
    }
    if (now < s_fill_next_ms) return;
    s_fill_next_ms = 0;
    life_t move = s_fill[esp_random() % (uint32_t)s_fill_n];
    for (int i = 0; i < 4 && move == s_fill_last && s_fill_n > 1; i++) {
        move = s_fill[esp_random() % (uint32_t)s_fill_n];
    }
    s_fill_last = move;
    life_start(move, 0, LIFE_FILL_MS, false, now);
}

static void life_frame(life_t move, int el, int dur) {
    const float half = sinf((float)M_PI * (float)el / (float)dur);   // 0 → 1 → 0 over the move
    switch (move) {
    case LIFE_LOOK_AROUND: {
        static const int8_t at[][2] = { {-GAZE_MAX + 3, 0}, {GAZE_MAX - 3, 0}, {0, -GAZE_MAX + 4}, {0, 0} };
        int k = el / 700 > 3 ? 3 : el / 700;
        if (life_step(k)) life_pupils(at[k][0], at[k][1]);
        break;
    }
    case LIFE_WINK: {
        int h = el < 300 ? 100 - 92 * el / 300 : el < 700 ? 8 : el < 1000 ? 8 + 92 * (el - 700) / 300 : 100;
        life_eyes(100, h);
        if (life_step(0)) show_mouth(MO_SMIRK);
        break;
    }
    case LIFE_YAWN:
        if (life_step(0)) {
            show_mouth(MO_OPEN);
            life_brows(-8);
        }
        life_eyes(100 - (int)(60 * half), 100 - (int)(60 * half));
        lv_obj_set_size(s_mouth_o, 40 + (int)(20 * half), 18 + (int)(34 * half));
        lv_obj_align(s_mouth_o, LV_ALIGN_CENTER, 0, MOUTH_DY);
        break;
    case LIFE_STRETCH:
        life_shift(0, -(int)(12 * half));
        life_eyes(100 - (int)(50 * half), 100 - (int)(50 * half));
        life_pupils(0, -(int)(10 * half));
        break;
    case LIFE_HUM: {
        // Only her pupils sway and her eyes blink now and then: small redraws, as the radio may
        // play under it for minutes (a whole-face sway every 40 ms is too much there).
        const int blink = el % LIFE_HUM_BLINK_MS > LIFE_HUM_BLINK_MS - 180;
        if (life_step(blink)) {
            show_mouth(MO_SMILE);
            life_eyes(blink ? 8 : 70, blink ? 8 : 70);
        }
        life_pupils((int)lroundf(5.0f * life_sin(el, 1250)), 3);
        break;
    }
    case LIFE_SNEEZE:
        if (el < 900) {            // it builds: eyes squeeze, brows up
            life_eyes(100 - 50 * el / 900, 100 - 50 * el / 900);
            life_brows(-10 * el / 900);
            life_pupils(0, -6);
        } else if (el < 1150) {    // atchoo
            if (life_step(1)) {
                life_shift(0, 10);
                life_eyes(5, 5);
                show_mouth(MO_OPEN);
            }
        } else {                   // back, blinking it off
            if (life_step(2)) {
                life_shift(0, 0);
                life_brows(0);
                life_pupils(0, 0);
                show_mouth(MO_NEUTRAL);
            }
            int h = el < 1500 ? 8 + 92 * (el - 1150) / 350 : 100;
            life_eyes(h, h);
        }
        break;
    case LIFE_HICCUP: {
        bool up = el % 900 < 150;
        if (life_step(up ? 1 + el / 900 : 0)) {
            life_shift(0, up ? -7 : 0);
            show_mouth(up ? MO_OPEN : MO_NEUTRAL);
        }
        break;
    }
    case LIFE_FLY:                 // a long beat is a long chase: the catch is the last 700 ms
        if (el < dur - 700) {      // she follows it with her eyes
            int fx = TFT_WIDTH / 2 + (int)lroundf(80.0f * life_sin(el, 1700));
            int fy = 40 + (int)lroundf(25.0f * life_sin(el, 900));
            if (life_step(0)) lv_obj_clear_flag(s_fly, LV_OBJ_FLAG_HIDDEN);
            lv_obj_set_pos(s_fly, fx - 4, fy - 4);
            life_pupils((fx - TFT_WIDTH / 2) * GAZE_MAX / 80, (fy - EYE_CY) * GAZE_MAX / 70);
        } else {                   // got it: a snap shut, then pleased
            if (life_step(1)) {
                lv_obj_add_flag(s_fly, LV_OBJ_FLAG_HIDDEN);
                life_pupils(0, 0);
                show_mouth(MO_BIG_SMILE);
            }
            int h = el < dur - 500 ? 8 : 8 + 92 * (el - (dur - 500)) / 300;
            life_eyes(h > 100 ? 100 : h, h > 100 ? 100 : h);
        }
        break;
    case LIFE_GIGGLE:
        if (life_step(0)) {
            show_mouth(MO_BIG_SMILE);
            life_blush(true);
            life_eyes(45, 45);
        }
        life_shift(0, (int)lroundf(3.0f * life_sin(el, 160)));
        break;
    case LIFE_DIZZY:
        if (life_step(el < 2200 ? 0 : 1)) show_mouth(MO_SMIRK);
        if (el < 2200) {           // her eyes go round
            float a = 2.0f * (float)M_PI * (float)el / 550.0f;
            life_pupils((int)lroundf(GAZE_MAX * cosf(a)), (int)lroundf(GAZE_MAX * sinf(a)));
        } else {                   // and she shakes it off
            life_pupils(0, 0);
            life_shift((int)lroundf(6.0f * life_sin(el, 200) * (float)(dur - el) / 800.0f), 0);
        }
        break;
    case LIFE_PEEK:                // up at the line in the pill
        if (life_step(0)) {
            life_pupils(0, -GAZE_MAX);
            life_brows(-4);
        }
        break;
    case LIFE_LOOK_DOOR:           // to the side, as at the door, and back for a moment
        if (life_step(el < 1700 || el > 2200 ? 0 : 1)) {
            life_pupils(s_life_phase ? 0 : GAZE_MAX, s_life_phase ? 0 : 6);
            life_brows(-4);
        }
        break;
    case LIFE_WELCOME:
        if (life_step(0)) {
            life_blush(true);
            if (!s_session_live) {   // on a call her mouth is the call's
                show_mouth(MO_BIG_SMILE);
                life_brows(-8);
            }
        }
        life_shift(0, el < 1500 ? -(int)fabsf(10.0f * sinf((float)M_PI * (float)el / 500.0f)) : 0);
        break;
    case LIFE_BOUNCE:
        if (life_step(0)) {
            show_mouth(MO_SMILE);
            life_brows(-6);
            life_pupils(0, 0);
        }
        life_shift(0, el < 1000 ? -(int)fabsf(8.0f * sinf((float)M_PI * (float)el / 500.0f)) : 0);
        break;
    case LIFE_PARTY:
        if (life_step(0)) {
            show_mouth(MO_BIG_SMILE);
            life_blush(true);
            for (int i = 0; i < CONFETTI_N; i++) {
                s_confetti_x[i] = (int16_t)(12 + i * 22 + (int)(esp_random() % 10));
                s_confetti_v[i] = (int16_t)(60 + (int)(esp_random() % 60));   // px a second
                lv_obj_clear_flag(s_confetti[i], LV_OBJ_FLAG_HIDDEN);
            }
        }
        for (int i = 0; i < CONFETTI_N; i++) {
            int y = (el * s_confetti_v[i] / 1000 + i * 37) % (TFT_HEIGHT + 20) - 12;
            int x = s_confetti_x[i] + (int)lroundf(5.0f * life_sin(el + i * 90, 700));
            lv_obj_set_pos(s_confetti[i], x, y);
        }
        break;
    case LIFE_CRESCENT:
        if (life_step(0)) {
            show_mouth(MO_SMILE);
            lv_obj_clear_flag(s_moon, LV_OBJ_FLAG_HIDDEN);
            lv_obj_clear_flag(s_moon_cut, LV_OBJ_FLAG_HIDDEN);
        }
        if ((el / 500) % 2) lv_obj_clear_flag(s_star, LV_OBJ_FLAG_HIDDEN);   // the star twinkles
        else lv_obj_add_flag(s_star, LV_OBJ_FLAG_HIDDEN);
        break;
    case LIFE_THINK:               // up and aside, as if working something out
        if (life_step(el < 2000 ? 0 : 1)) {
            life_pupils(s_life_phase ? 0 : -12, s_life_phase ? 0 : -14);
            life_brows(s_life_phase ? 0 : -6);
            show_mouth(s_life_phase ? MO_SMILE : MO_SMIRK);
        }
        break;
    case LIFE_STARTLE:             // a jump at nothing, then calm
        if (life_step(el < 600 ? 0 : 1)) {
            life_shift(0, s_life_phase ? 0 : -8);
            life_brows(s_life_phase ? 0 : -10);
            show_mouth(s_life_phase ? MO_SMILE : MO_OPEN);
        }
        break;
    case LIFE_SHY:
        if (life_step(el < 1300 ? 0 : 1)) {
            life_blush(true);
            show_mouth(MO_SMILE);
            life_eyes(70, 70);
            life_pupils(s_life_phase ? 10 : 0, GAZE_MAX - 6);
        }
        life_shift(0, (int)(4 * half));
        break;
    case LIFE_SIDE_EYE: {          // a slow, suspicious look to the side
        if (life_step(0)) {
            life_eyes(55, 55);
            life_brows(4);
            show_mouth(MO_SMIRK);
        }
        int dx = el < 800 ? GAZE_MAX * el / 800 : el < 1900 ? GAZE_MAX : GAZE_MAX * (2600 - el) / 700;
        life_pupils(dx, 0);
        break;
    }
    case LIFE_SIGH:
        if (life_step(0)) show_mouth(MO_NEUTRAL);
        life_eyes(100 - (int)(45 * half), 100 - (int)(45 * half));
        life_shift(0, (int)(6 * half));
        break;
    case LIFE_PEEKABOO: {          // hides behind closed eyes, then pops open
        if (el < 1300) {
            int h = el < 300 ? 100 - 92 * el / 300 : 8;
            life_eyes(h, h);
        } else if (life_step(1)) {
            life_eyes(100, 100);
            show_mouth(MO_BIG_SMILE);
            life_brows(-8);
            life_blush(true);
        }
        break;
    }
    case LIFE_SHIVER:
        if (life_step(0)) {
            show_mouth(MO_NEUTRAL);
            life_eyes(80, 80);
        }
        life_shift((int)lroundf(3.0f * life_sin(el, 80)), 0);
        break;
    case LIFE_NOD_OFF:             // dozes off where she sits, then wakes with a start
        if (el < 2400) {
            int h = 100 - 85 * el / 2400;
            life_eyes(h, h);
            life_shift(0, 8 * el / 2400);
            life_pupils(0, 8 * el / 2400);
        } else if (el < 2600) {
            if (life_step(1)) {
                life_shift(0, -6);
                life_eyes(100, 100);
                life_pupils(0, 0);
                life_brows(-10);
                show_mouth(MO_OPEN);
            }
        } else if (life_step(2)) {
            life_shift(0, 0);
            life_brows(0);
            show_mouth(MO_SMIRK);
        }
        break;
    case LIFE_CROSS_EYED:
        if (el < 1800) {
            if (life_step(0)) {
                life_pupils2(GAZE_MAX - 4, 4, -(GAZE_MAX - 4), 4);
                show_mouth(MO_SMIRK);
            }
        } else {
            if (life_step(1)) {
                life_pupils(0, 0);
                show_mouth(MO_BIG_SMILE);
            }
            life_shift(0, (int)lroundf(3.0f * life_sin(el, 160)));
        }
        break;
    case LIFE_BUBBLE:              // blows a bubble from her mouth till it pops
        if (el < 2800) {
            int d = 8 + 40 * el / 2800;
            if (life_step(0)) {
                show_mouth(MO_OPEN);
                lv_obj_set_size(s_mouth_o, 22, 22);
                lv_obj_align(s_mouth_o, LV_ALIGN_CENTER, 0, MOUTH_DY);
                lv_obj_clear_flag(s_bubble, LV_OBJ_FLAG_HIDDEN);
            }
            lv_obj_set_size(s_bubble, d, d);
            lv_obj_set_pos(s_bubble, TFT_WIDTH / 2 + 14 - d / 2, TFT_HEIGHT / 2 + MOUTH_DY - d - el / 40);
            life_pupils(8, GAZE_MAX - 4);
        } else {
            if (life_step(1)) {    // pop
                lv_obj_add_flag(s_bubble, LV_OBJ_FLAG_HIDDEN);
                show_mouth(MO_BIG_SMILE);
                life_pupils(0, 0);
            }
            int h = el < 3000 ? 8 : 100;
            life_eyes(h, h);
        }
        break;
    case LIFE_DANCE:
        if (life_step(0)) {
            show_mouth(MO_BIG_SMILE);
            life_blush(true);
            life_eyes(75, 75);
        }
        life_shift((int)lroundf(10.0f * life_sin(el, 900)),
                   -(int)fabsf(5.0f * life_sin(el, 900)));
        life_pupils(-(int)lroundf(8.0f * life_sin(el, 900)), 0);
        break;
    case LIFE_STARE:               // a staring contest she loses: a flurry of blinks
        if (el < 2000) {
            if (life_step(0)) {
                life_brows(-6);
                show_mouth(MO_NEUTRAL);
            }
        } else {
            if (life_step(1)) show_mouth(MO_SMILE);
            int h = ((el - 2000) / 120) % 2 ? 8 : 100;
            life_eyes(h, h);
        }
        break;
    case LIFE_WONDER:              // looks up at something lovely
        if (life_step(0)) {
            life_pupils(0, -GAZE_MAX + 2);
            show_mouth(MO_OPEN);
            life_brows(-10);
        }
        life_shift(0, -(int)(4 * half));
        break;
    case LIFE_NOD:                 // nods along, yes, yes
        if (life_step(0)) {
            show_mouth(MO_SMILE);
            life_pupils(0, 6);
        }
        life_shift(0, el < 1600 ? (int)fabsf(6.0f * sinf((float)M_PI * (float)el / 400.0f)) : 0);
        break;
    case LIFE_BLANKET: {           // cold: a shiver, then she pulls a blanket up to her nose
        const int up = el < 900 ? 0 : (el < 1700 ? (el - 900) * 100 / 800 : 100);
        if (life_step(el < 900 ? 0 : 1)) {
            if (s_life_phase == 0) {
                show_mouth(MO_NEUTRAL);
                life_brows(4);
            } else {
                lv_obj_clear_flag(s_blanket, LV_OBJ_FLAG_HIDDEN);
                lv_obj_move_foreground(s_blanket);
                show_mouth(MO_SMILE);
                life_blush(true);
                life_brows(0);
            }
        }
        if (el < 900) {
            life_shift((int)lroundf(3.0f * life_sin(el, 80)), 0);
        } else {
            life_shift(0, 0);
            lv_obj_set_y(s_blanket, TFT_HEIGHT - BLANKET_H * up / 100);
            const int h = 75 - (int)(10.0f * (1.0f + life_sin(el, 3000)));   // cosy, half shut
            life_eyes(h, h);
        }
        break;
    }
    case LIFE_SLEEP:               // «good night»: her eyes close slowly and she sleeps on
        if (life_step(0)) {
            show_mouth(MO_NEUTRAL);
            life_brows(0);
        }
        life_eyes(100 - 92 * el / dur, 100 - 92 * el / dur);
        life_shift(0, 6 * el / dur);
        life_pupils(0, 6 * el / dur);
        break;
    default:
        break;
    }
}

// LVGL task, every LIFE_TICK_MS: starts a move the server sent and plays the one under way.
static void life_timer_cb(lv_timer_t *t) {
    (void)t;
    int64_t now = esp_timer_get_time() / 1000;
    if (s_life_stop) {   // under s_mutex, as below: "still" (the radio stopped)
        s_life_stop = false;
        s_chain_n = s_chain_at = 0;
        s_life_reps = 0;
        life_end();
    }
    if (s_fill_stop) {   // under s_mutex: "still" ends the fill as well
        s_fill_stop = false;
        s_fill_n = 0;
        s_fill_until_ms = s_fill_next_ms = 0;
    }
    if (s_fill_pending_set) {   // under s_mutex: a beat's fill takes over from the last one
        s_fill_pending_set = false;
        memcpy(s_fill, s_fill_pending, sizeof(s_fill));
        s_fill_n = s_fill_pending_n;
        s_fill_gap_ms = s_fill_pending_gap;
        s_fill_until_ms = now + s_fill_pending_for;
        s_fill_next_ms = 0;
    }
    if (s_life_pending != LIFE_NONE) {   // under s_mutex: the LVGL task holds it here
        life_t move = s_life_pending;
        s_life_pending = LIFE_NONE;
        if (move == LIFE_HUM && s_life == LIFE_HUM && !s_glance_pending[0] && !s_chain_pending_n) {
            // The minute's hum while she hums: it only lasts longer, no jump back to the start.
            int left = s_life_pending_ms > LIFE_HUM_MAX_MS ? LIFE_HUM_MAX_MS : s_life_pending_ms;
            s_life_dur = (int)(now - s_life_start_ms) + left;
        } else if (s_chain_pending_n > 0) {   // a scene: its first move now, the rest after
            life_start(s_chain_pending[0], s_life_pending_ms, s_chain_pending_ms[0],
                       s_life_pending_talk, now);
            if (s_life != LIFE_NONE) {
                for (int i = 1; i < s_chain_pending_n; i++) {
                    s_chain[i - 1] = s_chain_pending[i];
                    s_chain_ms[i - 1] = s_chain_pending_ms[i];
                }
                s_chain_n = s_chain_pending_n - 1;
            }
            s_chain_pending_n = 0;
        } else {
            life_start(move, s_life_pending_ms, s_life_pending_ms, s_life_pending_talk, now);
        }
        s_glance_pending[0] = '\0';   // shown once: a fill move after it is hers alone, no line
    }
    if (s_life == LIFE_NONE) {
        life_fill_next(now);
        return;
    }
    s_fill_next_ms = 0;   // the rest is counted from the end of the move under way
    // A call, the app's mood, a focus session or a reaction of hers came: the move gives way.
    // Her answer's move gives way only to the app's mood or a focus session.
    const bool gives_way = s_life_talk
        ? (s_mood_from_app || s_focus_phase != 0)
        : ((s_session_live && s_life != LIFE_WELCOME) || s_mood_from_app || s_focus_phase != 0 ||
           (s_mood != MOOD_IDLE && !s_session_live));
    if (gives_way) {
        s_chain_n = s_chain_at = 0;
        s_life_reps = 0;
        life_end();
        return;
    }
    int el = (int)(now - s_life_start_ms);
    if (el >= s_life_dur) {
        life_next(now);
        if (s_life == LIFE_NONE) return;
        el = 0;
    }
    life_frame(s_life, el, s_life_dur);
}

static void banner_timer_cb(lv_timer_t *t) {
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
        lv_obj_set_pos(d, x0 + i * FOCUS_DOT_STEP, TFT_HEIGHT / 2 + FOCUS_DOTS_DY - FOCUS_DOT_D / 2);
        lv_obj_set_style_bg_opa(d, i < done ? LV_OPA_COVER : LV_OPA_TRANSP, 0);
        lv_obj_set_style_bg_color(d, lv_color_hex(0x21D07A), 0);
        lv_obj_clear_flag(d, LV_OBJ_FLAG_HIDDEN);
    }
}

// LVGL task: the ring and the time around her face while a session is live.
// face_set_focus only writes the volatiles.
static void focus_timer_cb(lv_timer_t *t) {
    (void)t;
    static int shown_sec = -1;
    static int shown_dots = -1;   // rounds * 100 + done, as drawn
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
        shown_dots = -1;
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
    if (rounds * 100 + done != shown_dots) {
        shown_dots = rounds * 100 + done;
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

// Idle for FACE_SLEEP_AFTER_MS → doze; face_set_mood resets the clock.
static void sleep_timer_cb(lv_timer_t *t) {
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

// ─── Demo: cycle every mood for hardware checks ───
#define FACE_DEMO 0
#if FACE_DEMO
static const char *MOOD_NAMES[MOOD_COUNT] = {
    "IDLE", "HAPPY", "CURIOUS", "SAD", "ALERT", "SURPRISED", "BIG_HAPPY",
    "FOCUSED", "BORED", "EXCITED", "LOVE", "ANGRY", "CONFUSED", "THINKING",
    "SLEEPY", "SHY", "PROUD", "WORRIED", "PLAYFUL", "CALM", "GRUMPY",
    "HOPEFUL", "GRATEFUL", "DISAPPOINTED", "SILLY", "LISTENING",
};
static void demo_timer_cb(lv_timer_t *t) {
    sandy_mood_t m = (s_mood + 1) % MOOD_COUNT;
    s_mood = m;
    g_current_mood = m;
    ESP_LOGI(TAG, "demo mood [%d/%d]: %s", (int)m + 1, MOOD_COUNT, MOOD_NAMES[m]);
}
#endif

// ─── Build the face objects ───
static lv_obj_t *make_eye(int x) {
    lv_obj_t *eye = lv_obj_create(lv_scr_act());
    lv_obj_set_size(eye, EYE_W, EYE_H);
    lv_obj_set_pos(eye, x, EYE_CY - EYE_H / 2);
    lv_obj_set_style_radius(eye, LV_RADIUS_CIRCLE, 0);   // round socket
    lv_obj_set_style_bg_color(eye, C_SOCKET, 0);
    // The app's glowing ring: a cyan rim, and a fainter one outside it for the glow. Shut,
    // the socket is a cyan bar: the app's closed lid.
    lv_obj_set_style_border_color(eye, C_CYAN, 0);
    lv_obj_set_style_border_opa(eye, 224, 0);
    lv_obj_set_style_border_width(eye, EYE_RING, 0);
    lv_obj_set_style_outline_color(eye, C_CYAN, 0);
    lv_obj_set_style_outline_opa(eye, LV_OPA_30, 0);
    lv_obj_set_style_outline_width(eye, 3, 0);
    lv_obj_set_style_outline_pad(eye, 0, 0);
    lv_obj_set_style_pad_all(eye, 0, 0);
    lv_obj_clear_flag(eye, LV_OBJ_FLAG_SCROLLABLE);
    return eye;
}

static void build_face(void) {
    lv_obj_set_style_bg_color(lv_scr_act(), C_BG, 0);
    lv_obj_clear_flag(lv_scr_act(), LV_OBJ_FLAG_SCROLLABLE);

    int cx = TFT_WIDTH / 2;

    // Her head's cyan outline along the screen's edge, behind everything (the app's head).
    lv_obj_t *head = lv_obj_create(lv_scr_act());
    lv_obj_set_size(head, TFT_WIDTH, TFT_HEIGHT);
    lv_obj_set_pos(head, 0, 0);
    lv_obj_set_style_radius(head, HEAD_RADIUS, 0);
    lv_obj_set_style_bg_opa(head, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_color(head, C_CYAN, 0);
    lv_obj_set_style_border_opa(head, LV_OPA_50, 0);
    lv_obj_set_style_border_width(head, 4, 0);
    lv_obj_set_style_pad_all(head, 0, 0);
    lv_obj_clear_flag(head, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);

    // Focus ring on the screen's edge, made before her face so it is drawn behind it.
    s_focus_ring = lv_arc_create(lv_scr_act());
    lv_obj_set_size(s_focus_ring, TFT_WIDTH, TFT_HEIGHT);
    lv_obj_set_pos(s_focus_ring, 0, 0);
    lv_arc_set_rotation(s_focus_ring, 270);
    lv_arc_set_bg_angles(s_focus_ring, 0, 360);
    lv_arc_set_range(s_focus_ring, 0, 1000);
    lv_arc_set_value(s_focus_ring, 1000);
    lv_obj_set_style_arc_color(s_focus_ring, lv_color_hex(FOCUS_TRACK), LV_PART_MAIN);
    lv_obj_set_style_arc_width(s_focus_ring, FOCUS_RING_W, LV_PART_MAIN);
    lv_obj_set_style_arc_color(s_focus_ring, lv_color_hex(0xFF8C00), LV_PART_INDICATOR);
    lv_obj_set_style_arc_width(s_focus_ring, FOCUS_RING_W, LV_PART_INDICATOR);
    lv_obj_set_style_arc_rounded(s_focus_ring, true, LV_PART_INDICATOR);
    lv_obj_remove_style(s_focus_ring, NULL, LV_PART_KNOB);
    lv_obj_clear_flag(s_focus_ring, LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(s_focus_ring, LV_OBJ_FLAG_HIDDEN);

    s_eye_l = make_eye(cx - EYE_DX - EYE_W / 2);
    s_eye_r = make_eye(cx + EYE_DX - EYE_W / 2);

    // Inside each socket, in drawing order: the iris (fixed), the pupil (looks around, may
    // pass the iris's edge onto the socket, as in the app), then the two glints, fixed to the
    // socket. Positions are from the socket's outer corner (LVGL places children inside the
    // ring, so the ring's width comes off).
    const int ipos = (EYE_W - IRIS_D) / 2 - EYE_RING;
    for (int i = 0; i < 2; i++) {
        lv_obj_t *eye = i ? s_eye_r : s_eye_l;
        lv_obj_t *iris = lv_obj_create(eye);
        style_circle(iris, IRIS_D, lv_color_hex(IR_BLUE));
        lv_obj_set_pos(iris, ipos, ipos);
        lv_obj_set_style_border_color(iris, C_CYAN, 0);
        lv_obj_set_style_border_opa(iris, LV_OPA_30, 0);
        lv_obj_set_style_border_width(iris, 2, 0);
        iris_set_color(iris, IR_BLUE);

        lv_obj_t *pupil = lv_obj_create(eye);
        style_circle(pupil, PUPIL_W, C_PUPIL);
        lv_obj_set_size(pupil, PUPIL_W, PUPIL_H);
        lv_obj_set_pos(pupil, PUPIL_X0, PUPIL_Y0);

        lv_obj_t *gloss = lv_obj_create(eye);
        style_circle(gloss, GLOSS_D, C_GLOSS);
        lv_obj_set_style_bg_opa(gloss, 209, 0);   // the app's 0.82
        lv_obj_set_pos(gloss, EYE_W / 2 - 21 - GLOSS_D / 2 - EYE_RING,
                       EYE_H / 2 - 21 - GLOSS_D / 2 - EYE_RING);
        lv_obj_t *gloss2 = lv_obj_create(eye);     // small secondary glint
        style_circle(gloss2, GLOSS2_D, C_GLOSS);
        lv_obj_set_style_bg_opa(gloss2, 66, 0);    // the app's 0.26
        lv_obj_set_pos(gloss2, EYE_W / 2 + 16 - GLOSS2_D / 2 - EYE_RING,
                       EYE_H / 2 + 18 - GLOSS2_D / 2 - EYE_RING);

        if (i) { s_iris_r = iris; s_pupil_r = pupil; }
        else   { s_iris_l = iris; s_pupil_l = pupil; }
    }

    for (int i = 0; i < 2; i++) {
        lv_obj_t *brow = lv_obj_create(lv_scr_act());
        lv_obj_set_size(brow, BROW_W, BROW_H);
        lv_obj_set_pos(brow, cx + (i ? BROW_DX : -BROW_DX) - BROW_W / 2, BROW_BASE_Y);
        lv_obj_set_style_radius(brow, BROW_H / 2, 0);
        lv_obj_set_style_bg_color(brow, C_BROW, 0);
        lv_obj_set_style_bg_opa(brow, 166, 0);    // the app's 0.65
        lv_obj_set_style_border_width(brow, 0, 0);
        lv_obj_set_style_transform_pivot_x(brow, BROW_W / 2, 0);
        lv_obj_set_style_transform_pivot_y(brow, BROW_H / 2, 0);
        lv_obj_clear_flag(brow, LV_OBJ_FLAG_SCROLLABLE);
        if (i) s_brow_r = brow;
        else   s_brow_l = brow;
    }

    // Mouth: arc (smile/frown), sized and placed by show_mouth
    s_mouth_arc = lv_arc_create(lv_scr_act());
    lv_obj_set_size(s_mouth_arc, 2 * 78 + MOUTH_LINE, 2 * 78 + MOUTH_LINE);
    lv_obj_align(s_mouth_arc, LV_ALIGN_CENTER, 0, 0);
    lv_arc_set_bg_angles(s_mouth_arc, 0, 0);
    lv_arc_set_angles(s_mouth_arc, 60, 120);
    lv_obj_set_style_arc_color(s_mouth_arc, C_CYAN, LV_PART_INDICATOR);
    lv_obj_set_style_arc_opa(s_mouth_arc, OPA_MOUTH, LV_PART_INDICATOR);
    lv_obj_set_style_arc_width(s_mouth_arc, MOUTH_LINE, LV_PART_INDICATOR);
    lv_obj_set_style_arc_rounded(s_mouth_arc, true, LV_PART_INDICATOR);
    lv_obj_remove_style(s_mouth_arc, NULL, LV_PART_KNOB);
    lv_obj_clear_flag(s_mouth_arc, LV_OBJ_FLAG_CLICKABLE);

    // Mouth: bar (neutral/flat), the app's thin line
    s_mouth_bar = lv_obj_create(lv_scr_act());
    lv_obj_set_size(s_mouth_bar, 78, MOUTH_LINE);
    lv_obj_align(s_mouth_bar, LV_ALIGN_CENTER, 0, MOUTH_DY);
    lv_obj_set_style_radius(s_mouth_bar, MOUTH_LINE / 2, 0);
    lv_obj_set_style_bg_color(s_mouth_bar, C_CYAN, 0);
    lv_obj_set_style_bg_opa(s_mouth_bar, OPA_MOUTH, 0);
    lv_obj_set_style_border_width(s_mouth_bar, 0, 0);
    lv_obj_set_style_transform_pivot_x(s_mouth_bar, 39, 0);
    lv_obj_set_style_transform_pivot_y(s_mouth_bar, MOUTH_LINE / 2, 0);
    lv_obj_clear_flag(s_mouth_bar, LV_OBJ_FLAG_SCROLLABLE);

    // Mouth: open (surprised, and while she speaks): a dark pill with a cyan rim
    s_mouth_o = lv_obj_create(lv_scr_act());
    style_circle(s_mouth_o, 34, C_PUPIL);
    lv_obj_set_size(s_mouth_o, 59, 31);
    lv_obj_set_style_border_color(s_mouth_o, C_CYAN, 0);
    lv_obj_set_style_border_opa(s_mouth_o, OPA_MOUTH, 0);
    lv_obj_set_style_border_width(s_mouth_o, 6, 0);
    lv_obj_align(s_mouth_o, LV_ALIGN_CENTER, 0, MOUTH_DY);

    s_blush_l = lv_obj_create(lv_scr_act());
    style_circle(s_blush_l, 18, C_BLUSH);
    lv_obj_align(s_blush_l, LV_ALIGN_CENTER, -82, 40);
    s_blush_r = lv_obj_create(lv_scr_act());
    style_circle(s_blush_r, 18, C_BLUSH);
    lv_obj_align(s_blush_r, LV_ALIGN_CENTER, 82, 40);

    // The time, small under her mouth (Montserrat 14, the only Latin font).
    s_focus_time = lv_label_create(lv_scr_act());
    lv_obj_set_width(s_focus_time, 80);
    lv_obj_set_style_text_align(s_focus_time, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(s_focus_time, lv_color_hex(0xFF8C00), 0);
    lv_label_set_text(s_focus_time, "0:00");
    lv_obj_align(s_focus_time, LV_ALIGN_CENTER, 0, FOCUS_TIME_DY);
    lv_obj_add_flag(s_focus_time, LV_OBJ_FLAG_HIDDEN);

    // What he is focusing on, above her brows: Arabic joined right to left, never cut (a long
    // one goes on to the next line).
    s_focus_label = lv_label_create(lv_scr_act());
    lv_obj_set_width(s_focus_label, FOCUS_LABEL_W);
    lv_obj_set_style_text_font(s_focus_label, &lv_font_dejavu_16_persian_hebrew, 0);
    lv_obj_set_style_text_color(s_focus_label, C_BROW, 0);
    lv_obj_set_style_text_align(s_focus_label, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_base_dir(s_focus_label, LV_BASE_DIR_AUTO, 0);
    lv_label_set_long_mode(s_focus_label, LV_LABEL_LONG_WRAP);
    lv_label_set_text(s_focus_label, "");
    lv_obj_align(s_focus_label, LV_ALIGN_TOP_MID, 0, 18);
    lv_obj_add_flag(s_focus_label, LV_OBJ_FLAG_HIDDEN);

    for (int i = 0; i < FOCUS_DOTS_MAX; i++) {
        s_focus_dot[i] = lv_obj_create(lv_scr_act());
        style_circle(s_focus_dot[i], FOCUS_DOT_D, lv_color_hex(0x21D07A));
        lv_obj_set_style_bg_opa(s_focus_dot[i], LV_OPA_TRANSP, 0);
        lv_obj_set_style_border_color(s_focus_dot[i], C_CYAN, 0);   // a hollow one: her cyan
        lv_obj_set_style_border_opa(s_focus_dot[i], LV_OPA_60, 0);
        lv_obj_set_style_border_width(s_focus_dot[i], 1, 0);
        lv_obj_add_flag(s_focus_dot[i], LV_OBJ_FLAG_HIDDEN);
    }

    // Her small moves' props, hidden till a move shows them: a fly, a bubble, confetti, a crescent and
    // a star low on her left cheek, inside her head's round corner.
    s_fly = lv_obj_create(lv_scr_act());
    style_circle(s_fly, 8, lv_color_hex(0x8FA3B0));
    lv_obj_add_flag(s_fly, LV_OBJ_FLAG_HIDDEN);
    static const uint32_t CONFETTI_C[] = { 0x00D4FF, 0x21D07A, 0xFFB020, 0xFF5FA0, 0x35C6FF };
    for (int i = 0; i < CONFETTI_N; i++) {
        s_confetti[i] = lv_obj_create(lv_scr_act());
        style_circle(s_confetti[i], 6, lv_color_hex(CONFETTI_C[i % 5]));
        lv_obj_set_size(s_confetti[i], 6, 10);
        lv_obj_set_style_radius(s_confetti[i], 2, 0);
        lv_obj_add_flag(s_confetti[i], LV_OBJ_FLAG_HIDDEN);
    }
    s_blanket = lv_obj_create(lv_scr_act());   // up to her nose: her eyes stay out
    lv_obj_remove_style_all(s_blanket);
    lv_obj_set_size(s_blanket, TFT_WIDTH + 20, BLANKET_H + 30);
    lv_obj_set_x(s_blanket, -10);
    lv_obj_set_style_radius(s_blanket, 36, 0);
    lv_obj_set_style_bg_color(s_blanket, lv_color_hex(0x8E5BD0), 0);
    lv_obj_set_style_bg_opa(s_blanket, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(s_blanket, lv_color_hex(0xC9A8FF), 0);
    lv_obj_set_style_border_width(s_blanket, 4, 0);
    lv_obj_set_style_border_side(s_blanket, LV_BORDER_SIDE_TOP, 0);
    lv_obj_clear_flag(s_blanket, LV_OBJ_FLAG_CLICKABLE | LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(s_blanket, LV_OBJ_FLAG_HIDDEN);
    s_bubble = lv_obj_create(lv_scr_act());
    style_circle(s_bubble, 8, C_CYAN);
    lv_obj_set_style_bg_opa(s_bubble, LV_OPA_20, 0);
    lv_obj_set_style_border_color(s_bubble, C_CYAN, 0);
    lv_obj_set_style_border_width(s_bubble, 2, 0);
    lv_obj_set_style_border_opa(s_bubble, LV_OPA_COVER, 0);
    lv_obj_add_flag(s_bubble, LV_OBJ_FLAG_HIDDEN);
    s_moon = lv_obj_create(lv_scr_act());
    style_circle(s_moon, 30, lv_color_hex(0xFFD36B));
    lv_obj_set_pos(s_moon, 24, 166);
    lv_obj_add_flag(s_moon, LV_OBJ_FLAG_HIDDEN);
    s_moon_cut = lv_obj_create(lv_scr_act());
    style_circle(s_moon_cut, 26, C_BG);
    lv_obj_set_pos(s_moon_cut, 32, 161);
    lv_obj_add_flag(s_moon_cut, LV_OBJ_FLAG_HIDDEN);
    s_star = lv_obj_create(lv_scr_act());
    style_circle(s_star, 6, lv_color_hex(0xFFD36B));
    lv_obj_set_pos(s_star, 60, 170);
    lv_obj_add_flag(s_star, LV_OBJ_FLAG_HIDDEN);

    // What she is busy with: her cyan rim on her dark cyan, like the note's bubble, above her
    // brows; Arabic joined right to left. Never cut: a long line goes on to a second line.
    s_busy = lv_label_create(lv_scr_act());
    lv_obj_set_width(s_busy, BUSY_W);
    lv_obj_set_style_text_font(s_busy, &lv_font_dejavu_16_persian_hebrew, 0);
    lv_obj_set_style_text_color(s_busy, C_CYAN, 0);
    lv_obj_set_style_text_align(s_busy, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_base_dir(s_busy, LV_BASE_DIR_AUTO, 0);
    lv_obj_set_style_bg_color(s_busy, lv_color_hex(0x00192A), 0);
    lv_obj_set_style_bg_opa(s_busy, LV_OPA_COVER, 0);
    lv_obj_set_style_border_color(s_busy, C_CYAN, 0);
    lv_obj_set_style_border_width(s_busy, 2, 0);
    lv_obj_set_style_radius(s_busy, 12, 0);
    lv_obj_set_style_pad_hor(s_busy, 6, 0);
    lv_obj_set_style_pad_ver(s_busy, 2, 0);
    lv_label_set_long_mode(s_busy, LV_LABEL_LONG_WRAP);
    lv_label_set_text(s_busy, "");
    lv_obj_align(s_busy, LV_ALIGN_TOP_MID, 0, BUSY_Y);
    lv_obj_add_flag(s_busy, LV_OBJ_FLAG_HIDDEN);

    // Status banner: bottom strip, amber on black, above the face.
    s_banner = lv_label_create(lv_scr_act());
    lv_obj_set_style_text_color(s_banner, lv_color_hex(0xFF8C00), 0);
    lv_obj_set_style_bg_color(s_banner, C_BG, 0);
    lv_obj_set_style_bg_opa(s_banner, LV_OPA_70, 0);
    lv_obj_set_style_pad_all(s_banner, 4, 0);
    lv_label_set_text(s_banner, "");
    lv_obj_align(s_banner, LV_ALIGN_BOTTOM_MID, 0, -8);
    lv_obj_add_flag(s_banner, LV_OBJ_FLAG_HIDDEN);

    apply_look(MOOD_IDLE);

    // Blink, eye drift, dozing.
    lv_timer_create(blink_timer_cb, 3000, NULL);
    lv_timer_create(drift_timer_cb, 600, NULL);
    lv_timer_create(mood_timer_cb, 60, NULL);
    lv_timer_create(sleep_timer_cb, 10000, NULL);
    lv_timer_create(focus_timer_cb, 250, NULL);
    lv_timer_create(banner_timer_cb, 200, NULL);
    lv_timer_create(busy_timer_cb, 250, NULL);
    lv_timer_create(life_timer_cb, LIFE_TICK_MS, NULL);
    lv_timer_create(breathe_timer_cb, 120, NULL);
    lv_timer_create(lipsync_timer_cb, 50, NULL);

    // Owner's text/picture panel, ticked from this loop so all LVGL calls stay on one task.
    screen_lvgl_build(lv_scr_act());
    lv_obj_move_foreground(s_banner);   // above the picture panel too
    lv_timer_create(screen_timer_cb, 100, NULL);
    lv_timer_create(stuck_face_timer_cb, 500, NULL);
#if FACE_DEMO
    lv_timer_create(demo_timer_cb, 5000, NULL);   // cycle all moods, 5 s each
#endif
}

// ─── LCD hardware init ───
static esp_err_t _lcd_init(void) {
    ledc_timer_config_t bl_timer = {
        .speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_8_BIT,
        .timer_num = LEDC_TIMER_2, .freq_hz = 5000, .clk_cfg = LEDC_AUTO_CLK,
    };
    ESP_RETURN_ON_ERROR(ledc_timer_config(&bl_timer), TAG, "backlight timer");
    ledc_channel_config_t bl_ch = {
        .gpio_num = PIN_TFT_BLK, .speed_mode = LEDC_LOW_SPEED_MODE,
        .channel = LEDC_CHANNEL_2, .timer_sel = LEDC_TIMER_2, .duty = 200, .hpoint = 0,
    };
    ESP_RETURN_ON_ERROR(ledc_channel_config(&bl_ch), TAG, "backlight channel");

    spi_bus_config_t bus = {
        .mosi_io_num = PIN_TFT_MOSI, .miso_io_num = -1, .sclk_io_num = PIN_TFT_SCLK,
        .quadwp_io_num = -1, .quadhd_io_num = -1, .max_transfer_sz = TFT_WIDTH * LCD_BUF_LINES * 2,
    };
    ESP_RETURN_ON_ERROR(spi_bus_initialize(SPI2_HOST, &bus, SPI_DMA_CH_AUTO), TAG, "spi bus");

    esp_lcd_panel_io_handle_t io;
    esp_lcd_panel_io_spi_config_t io_cfg = {
        .dc_gpio_num = PIN_TFT_DC, .cs_gpio_num = PIN_TFT_CS,
        .pclk_hz = 40 * 1000 * 1000, .lcd_cmd_bits = 8, .lcd_param_bits = 8,
        .spi_mode = 0, .trans_queue_depth = 10,
        .on_color_trans_done = _on_flush_ready, .user_ctx = &s_drv,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_io_spi((esp_lcd_spi_bus_handle_t)SPI2_HOST, &io_cfg, &io),
                        TAG, "panel io");

    esp_lcd_panel_dev_config_t panel_cfg = {
        .reset_gpio_num = PIN_TFT_RST, .rgb_ele_order = LCD_RGB_ELEMENT_ORDER_RGB, .bits_per_pixel = 16,
    };
    ESP_RETURN_ON_ERROR(esp_lcd_new_panel_st7789(io, &panel_cfg, &s_panel), TAG, "st7789");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_reset(s_panel), TAG, "reset");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_init(s_panel), TAG, "init");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_invert_color(s_panel, true), TAG, "invert");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_set_gap(s_panel, 0, 0), TAG, "gap");
    ESP_RETURN_ON_ERROR(esp_lcd_panel_disp_on_off(s_panel, true), TAG, "display on");
    return ESP_OK;
}

static esp_err_t _lvgl_init(void) {
    lv_init();
    lv_disp_draw_buf_init(&s_draw_buf, s_buf1, s_buf2, TFT_WIDTH * LCD_BUF_LINES);
    lv_disp_drv_init(&s_drv);
    s_drv.hor_res = TFT_WIDTH;
    s_drv.ver_res = TFT_HEIGHT;
    s_drv.flush_cb = _flush_cb;
    s_drv.draw_buf = &s_draw_buf;
    s_drv.user_data = &s_drv;
    s_disp = lv_disp_drv_register(&s_drv);

    const esp_timer_create_args_t tick_args = { .callback = _tick_cb, .name = "lvgl_tick" };
    esp_timer_handle_t tick_timer;
    ESP_RETURN_ON_ERROR(esp_timer_create(&tick_args, &tick_timer), TAG, "lvgl tick");
    ESP_RETURN_ON_ERROR(esp_timer_start_periodic(tick_timer, LVGL_TICK_PERIOD_MS * 1000),
                        TAG, "lvgl tick start");
    return ESP_OK;
}

// ─── Public API ───
esp_err_t face_init(void) {
    // Return errors instead of aborting: face_set_* only writes variables, so the robot runs without a face.
    s_mutex = xSemaphoreCreateMutex();
    if (!s_mutex) return ESP_ERR_NO_MEM;
    ESP_RETURN_ON_ERROR(_lcd_init(), TAG, "display");
    ESP_RETURN_ON_ERROR(_lvgl_init(), TAG, "lvgl");
    if (xSemaphoreTake(s_mutex, portMAX_DELAY)) {
        build_face();
        xSemaphoreGive(s_mutex);
    }
    // Core 0: core 1 carries the audio (the amp, the mics, the echo cancelling's feed).
    if (xTaskCreatePinnedToCore(_lvgl_task, "lvgl", LVGL_TASK_STACK, NULL,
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

// `src` into `dst` (`cap` bytes with its end), never cutting a letter in half.
static void copy_letters(char *dst, size_t cap, const char *src) {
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

static life_t life_named(const char *name, size_t len) {
    for (size_t i = 0; i < sizeof(LIFE_MOVES) / sizeof(LIFE_MOVES[0]); i++) {
        if (strlen(LIFE_MOVES[i].name) == len && !strncmp(name, LIFE_MOVES[i].name, len)) {
            return LIFE_MOVES[i].move;
        }
    }
    return LIFE_NONE;
}

void face_idle_beat(const char *move, const char *line, int ms, bool talk) {
    // From the link's task: a bounded wait, as for the banner. The LVGL task starts it.
    if (line == NULL) line = "";
    if (move && !strcmp(move, "still")) {   // the radio stopped: whatever she plays ends
        const bool held = s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(500)) == pdTRUE;
        if (s_mutex && !held) return;
        s_life_stop = true;
        s_life_pending = LIFE_NONE;
        s_chain_pending_n = 0;
        s_fill_stop = true;
        s_fill_pending_set = false;
        s_fill_pending_n = 0;
        if (held) xSemaphoreGive(s_mutex);
        return;
    }
    // A scene: "sigh+look_around+fly:14000", the moves she lacks left out.
    life_t steps[LIFE_CHAIN_MAX];
    int steps_ms[LIFE_CHAIN_MAX], n = 0;
    life_t m = LIFE_NONE;
    if (move && strchr(move, '+')) {
        const char *p = move;
        while (*p && n < LIFE_CHAIN_MAX) {
            const char *end = strchr(p, '+');
            size_t len = end ? (size_t)(end - p) : strlen(p);
            const char *colon = memchr(p, ':', len);
            life_t step = life_named(p, colon ? (size_t)(colon - p) : len);
            if (step != LIFE_NONE) {
                steps[n] = step;
                steps_ms[n++] = colon ? atoi(colon + 1) : 0;
            }
            if (!end) break;
            p = end + 1;
        }
        if (n > 0) m = steps[0];
    } else if (move) {
        m = life_named(move, strlen(move));
    }
    if (m == LIFE_NONE && !line[0]) {   // a move from a newer server, and nothing to say
        ESP_LOGI(TAG, "idle: move %.20s not known here", move ? move : "");
        return;
    }
    const bool locked = s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(500)) == pdTRUE;
    if (s_mutex && !locked) {
        ESP_LOGW(TAG, "idle move dropped: the display is busy");
        return;
    }
    copy_letters(s_glance_pending, sizeof(s_glance_pending), line);
    screen_text_western_digits(s_glance_pending);   // LVGL draws Arabic digits backwards
    s_life_pending_ms = ms;
    s_life_pending_talk = talk;
    s_chain_pending_n = n;
    for (int i = 0; i < n; i++) {
        s_chain_pending[i] = steps[i];
        s_chain_pending_ms[i] = steps_ms[i];
    }
    s_life_pending = m == LIFE_NONE ? LIFE_PEEK : m;   // a line with a move she lacks: she peeks
    if (locked) xSemaphoreGive(s_mutex);
}

void face_idle_fill(const char *moves, int gap_ms, int for_ms) {
    // From the link's task, right after the beat it came with: "fly,bubble,fly,wink", the moves
    // she lacks left out, at most LIFE_FILL_MAX. Empty, or no time: no fill.
    life_t got[LIFE_FILL_MAX];
    int n = 0;
    const char *p = moves ? moves : "";
    while (*p && n < LIFE_FILL_MAX) {
        const char *end = strchr(p, ',');
        size_t len = end ? (size_t)(end - p) : strlen(p);
        life_t m = life_named(p, len);
        if (m != LIFE_NONE) got[n++] = m;
        if (!end) break;
        p = end + 1;
    }
    if (gap_ms < LIFE_FILL_GAP_MIN_MS) gap_ms = LIFE_FILL_GAP_MIN_MS;
    if (for_ms > LIFE_FILL_FOR_MAX_MS) for_ms = LIFE_FILL_FOR_MAX_MS;
    if (for_ms < 0) for_ms = 0;
    const bool locked = s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(500)) == pdTRUE;
    if (s_mutex && !locked) {
        ESP_LOGW(TAG, "idle fill dropped: the display is busy");
        return;
    }
    memcpy(s_fill_pending, got, sizeof(life_t) * (size_t)n);
    s_fill_pending_n = for_ms > 0 ? n : 0;
    s_fill_pending_gap = gap_ms;
    s_fill_pending_for = for_ms;
    s_fill_pending_set = true;
    if (locked) xSemaphoreGive(s_mutex);
}

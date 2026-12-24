// Sandy's face: native LVGL objects, so blinks and eye moves repaint only the
// changed region. Solid shapes only, never thin hairlines.

#include "sandy_face.h"
#include "sandy_face_priv.h"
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

// ─── The LVGL task and its lock ───
#define LVGL_TASK_STACK         6144
#define LVGL_TASK_PRIORITY      5
SemaphoreHandle_t      s_mutex;

volatile sandy_mood_t s_mood = MOOD_IDLE;

// ─── Her small moves between tasks (`idle`, features/idle_life) ───
// The server picks a move every few minutes and names it; she plays it here by herself, a frame
// every LIFE_TICK_MS, with blink, drift and breathing waiting until it ends. A line with it
// shows in the busy pill (when no busy line is up) for the beat's `ms`.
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
static int       s_life_reps;                  // times the move plays again before it ends
static bool      s_life_talk;                  // her answer's move: it may play over a call
static life_t    s_chain[LIFE_CHAIN_MAX];      // the scene's moves still to come
static int       s_chain_ms[LIFE_CHAIN_MAX];
static int       s_chain_n, s_chain_at;
volatile bool s_life_on;                // a move plays: blink, drift and breathing wait
char      s_glance_text[128];
int64_t   s_glance_until_ms;
bool      s_glance_dirty;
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

// LVGL task, every LIFE_TICK_MS: starts a move the server sent and plays the one under way.
void life_timer_cb(lv_timer_t *t) {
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

void build_face(void) {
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

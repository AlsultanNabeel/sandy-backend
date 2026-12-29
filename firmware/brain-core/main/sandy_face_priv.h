#pragma once
// What the parts of her face (sandy_face*.c) share with each other and with nobody else: the rest
// of the robot uses sandy_face.h. Each name is defined, with its full story, in the part it is
// listed under. LVGL objects are touched by the LVGL task only (or by face_init before it runs);
// what other tasks hand over is written under s_mutex, which the LVGL task holds as it draws.

#include "config.h"
#include "sandy_face.h"
#include "sandy_types.h"

#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "lvgl.h"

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

// ─── Her mood, and the timers that follow it (sandy_face.c) ───
extern SemaphoreHandle_t s_mutex;
extern volatile sandy_mood_t s_mood;
extern volatile bool s_session_live;
extern volatile bool s_mood_from_app;
extern _Atomic int64_t s_last_active_ms;
extern bool s_sleep_asked;
void mood_timer_cb(lv_timer_t *t);
void sleep_timer_cb(lv_timer_t *t);
void stuck_face_timer_cb(lv_timer_t *t);
void screen_timer_cb(lv_timer_t *t);

// ─── The display and LVGL (sandy_face_lcd.c) ───
esp_err_t face_lcd_init(void);
esp_err_t face_lvgl_init(void);
void face_lvgl_task(void *arg);

// ─── The face's objects, made once (sandy_face_build.c) ───
void build_face(void);

// ─── Her look: eyes, brows, mouth (sandy_face_look.c) ───
typedef enum { MO_NEUTRAL, MO_SMILE, MO_BIG_SMILE, MO_FROWN, MO_OPEN, MO_FLAT, MO_SMIRK } mouth_t;
extern lv_obj_t *s_eye_l, *s_eye_r;
extern lv_obj_t *s_iris_l, *s_iris_r;
extern lv_obj_t *s_pupil_l, *s_pupil_r;
extern lv_obj_t *s_brow_l, *s_brow_r;
extern lv_obj_t *s_mouth_arc;
extern lv_obj_t *s_mouth_bar;
extern lv_obj_t *s_mouth_o;
extern lv_obj_t *s_blush_l, *s_blush_r;
void style_circle(lv_obj_t *o, int d, lv_color_t c);
void iris_set_color(lv_obj_t *iris, uint32_t rgb);
void eye_h_cb(void *obj, int32_t h);
void apply_look(sandy_mood_t mood);
void show_mouth(mouth_t m);
void blink_timer_cb(lv_timer_t *t);
void breathe_timer_cb(lv_timer_t *t);
void drift_timer_cb(lv_timer_t *t);
void lipsync_timer_cb(lv_timer_t *t);

// ─── The old look or the new one (sandy_face_switch.c) ───
const char *face_mood_name(sandy_mood_t mood);   // sandy_face.c's names, "" for none
void look_init(void);
void old_look_timer(lv_timer_t *t);   // one that rests while the new look is on
bool look_switch(void);
void home_look(sandy_mood_t mood);
void home_follow(void);

// ─── The focus session around her face (sandy_face_focus.c) ───
#define FOCUS_TRACK    0x0A2533    // the ring's track: her dark cyan
#define FOCUS_RING_W   5           // thin, so it stays outside her eyes
#define FOCUS_TIME_DY  88          // the time's centre below the screen's, under the mouth
// A dot for each round he planned, under the time; filled green as each is finished.
#define FOCUS_DOTS_MAX 12          // focus_store caps cycles at 12
#define FOCUS_DOT_D    6
#define FOCUS_DOT_STEP 8           // twelve fit inside the ring that low (94 px)
#define FOCUS_DOTS_DY  102
// Around the new look, whose body is where her mouth was: the time over her head, the dots under
// her feet.
#define FOCUS_NEW_TIME_DY (-48)
#define FOCUS_NEW_DOTS_DY 108
#define FOCUS_LABEL_W  140         // inside the ring, from its top down
extern lv_obj_t *s_focus_ring;
extern lv_obj_t *s_focus_time;
extern lv_obj_t *s_focus_dot[FOCUS_DOTS_MAX];
extern lv_obj_t *s_focus_label;
extern char s_focus_label_text[192];
extern volatile int s_focus_phase;
extern volatile int s_focus_total;
void focus_place(bool new_look);
int focus_remaining_now(int64_t now_ms);
void focus_ring_tip(int64_t now_ms, int *dx, int *dy);
void focus_timer_cb(lv_timer_t *t);

// ─── The lines of text: the status banner and the busy pill (sandy_face_lines.c) ───
#define BUSY_W         150         // inside her head's round corners that high
#define BUSY_Y         10
extern lv_obj_t *s_banner;
extern lv_obj_t *s_busy;
void copy_letters(char *dst, size_t cap, const char *src);
void banner_timer_cb(lv_timer_t *t);
void busy_timer_cb(lv_timer_t *t);

// ─── Her small moves: what each one looks like (sandy_face_moves.c) ───
typedef enum { LIFE_NONE, LIFE_LOOK_AROUND, LIFE_WINK, LIFE_YAWN, LIFE_STRETCH, LIFE_HUM,
               LIFE_SNEEZE, LIFE_HICCUP, LIFE_FLY, LIFE_GIGGLE, LIFE_DIZZY, LIFE_PEEK,
               LIFE_LOOK_DOOR, LIFE_WELCOME, LIFE_BOUNCE, LIFE_PARTY, LIFE_CRESCENT,
               LIFE_THINK, LIFE_STARTLE, LIFE_SHY, LIFE_SIDE_EYE, LIFE_SIGH, LIFE_PEEKABOO,
               LIFE_SHIVER, LIFE_NOD_OFF, LIFE_CROSS_EYED, LIFE_BUBBLE, LIFE_DANCE, LIFE_STARE,
               LIFE_WONDER, LIFE_NOD, LIFE_BLANKET, LIFE_SLEEP } life_t;
#define CONFETTI_N         10
#define BLANKET_H          (TFT_HEIGHT / 2 - 25)   // from her chin to just under her eyes
extern int s_life_phase;
extern lv_obj_t *s_fly;
extern lv_obj_t *s_bubble;
extern lv_obj_t *s_blanket;
extern lv_obj_t *s_confetti[CONFETTI_N];
extern lv_obj_t *s_moon, *s_moon_cut, *s_star;
void life_pupils(int dx, int dy);
void life_eyes(int pct_l, int pct_r);
void life_shift(int dx, int dy);
void life_frame(life_t move, int el, int dur);

// ─── Her small moves: which one plays, and when (sandy_face_life.c) ───
#define LIFE_TICK_MS       40
extern volatile bool s_life_on;
extern char s_glance_text[128];
extern int64_t s_glance_until_ms;
extern bool s_glance_dirty;
void life_timer_cb(lv_timer_t *t);

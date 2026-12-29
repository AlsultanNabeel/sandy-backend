// Her look: what each mood does to her eyes, brows and mouth, and the small life in them (blinks,
// breathing, a wandering gaze, the mouth that follows her voice).

#include "sandy_face_priv.h"
#include "sandy_home.h"

#include <math.h>

#include "esp_random.h"
#include "esp_timer.h"
#if ENABLE_VOICE
#include "sandy_voice.h"
#endif

// ─── Face objects ───
lv_obj_t *s_eye_l, *s_eye_r;          // sclera
lv_obj_t *s_iris_l, *s_iris_r;        // iris, fixed in the socket
lv_obj_t *s_pupil_l, *s_pupil_r;      // the pupil: what looks around
lv_obj_t *s_brow_l, *s_brow_r;
lv_obj_t *s_mouth_arc;                // smile / frown
lv_obj_t *s_mouth_bar;                // neutral / flat
lv_obj_t *s_mouth_o;                  // open (surprised) — and her speaking mouth
lv_obj_t *s_blush_l, *s_blush_r;

static int64_t s_next_glance_ms = 0;             // her next look at the ring (LVGL task only)

static int16_t  s_eye_target_h = EYE_H;

// ─── Mood → look ───
static mouth_t s_look_mouth = MO_NEUTRAL;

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

// ─── Small style helpers ───
void style_circle(lv_obj_t *o, int d, lv_color_t c) {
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
void iris_set_color(lv_obj_t *iris, uint32_t rgb) {
    const lv_color_t c = lv_color_hex(rgb);
    lv_obj_set_style_bg_color(iris, lv_color_mix(C_WHITE, c, 100), 0);
    lv_obj_set_style_bg_grad_color(iris, lv_color_mix(lv_color_hex(0x000000), c, 110), 0);
    lv_obj_set_style_bg_grad_dir(iris, LV_GRAD_DIR_VER, 0);
}

// ─── Eye blink / openness (height only → partial repaint) ───
void eye_h_cb(void *obj, int32_t h) {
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
void blink_timer_cb(lv_timer_t *t) {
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
void breathe_timer_cb(lv_timer_t *t) {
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

void drift_timer_cb(lv_timer_t *t) {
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
void apply_look(sandy_mood_t mood) {
    if (mood >= MOOD_COUNT) mood = MOOD_IDLE;
    if (home_on()) {
        home_look(mood);
        return;
    }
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

void show_mouth(mouth_t m) {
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
void lipsync_timer_cb(lv_timer_t *t) {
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

// Her small moves, frame by frame: what each one does to her face and its props. Which one plays,
// and when, is sandy_face_life.c's.

#include "sandy_face_priv.h"

#include <math.h>

#include "esp_random.h"

#define LIFE_HUM_BLINK_MS  4200

int       s_life_phase;                 // a move's step, so a one-off change runs once

lv_obj_t *s_fly;                        // the fly she chases
lv_obj_t *s_bubble;                     // the bubble she blows
lv_obj_t *s_blanket;                    // the blanket she wraps herself in when cold

lv_obj_t *s_confetti[CONFETTI_N];
static int16_t   s_confetti_x[CONFETTI_N], s_confetti_v[CONFETTI_N];
lv_obj_t *s_moon, *s_moon_cut, *s_star; // a crescent and a star, low on her left cheek

// ─── Her small moves: the engine (LVGL task) ───
void life_pupils(int dx, int dy) {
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

void life_eyes(int pct_l, int pct_r) {
    eye_h_cb(s_eye_l, pct_l < 9 * 100 / EYE_H ? 8 : EYE_H * pct_l / 100);
    eye_h_cb(s_eye_r, pct_r < 9 * 100 / EYE_H ? 8 : EYE_H * pct_r / 100);
}

static void life_brows(int dy) {
    lv_obj_set_y(s_brow_l, BROW_BASE_Y + dy);
    lv_obj_set_y(s_brow_r, BROW_BASE_Y + dy);
}

// Her whole face moves together (a hop, a sway), by translate, so nothing is re-laid out.
void life_shift(int dx, int dy) {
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

void life_frame(life_t move, int el, int dur) {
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

// A small Sandy for screens that cover the big face (see sandy_mini_face.h). Her face from
// sandy_face_priv.h, scaled: every size here is the big face's (a 94 px socket) times d / 94.

#include "config.h"
#if ENABLE_FACE

#include "sandy_mini_face.h"
#include "esp_random.h"
#include "lvgl.h"

#define MF_CYAN     lv_color_hex(0x00D4FF)   // the app's accent
#define MF_SOCKET   lv_color_hex(0x000B1C)
#define MF_PUPIL    lv_color_hex(0x000512)
#define MF_WHITE    lv_color_hex(0xFFFFFF)
#define MF_IRIS     0x00B4E6                  // her resting iris
#define MF_HEAD     lv_color_hex(0x003C9E)   // the new look: her head, its rim, her eyes
#define MF_HEAD_LOW lv_color_hex(0x0A5FD8)
#define MF_RIM      lv_color_hex(0x7FD8FF)
#define MF_LIGHT    lv_color_hex(0xF2FDFF)
#define MF_SHUT_H   2                         // a socket shut to a line
#define MF_BIG      94                        // the big face's socket

// d * n / 94, at least `min`.
static int mf_scale(int d, int n, int min) {
    int v = d * n / MF_BIG;
    return v < min ? min : v;
}

static void mf_circle(lv_obj_t *o, int w, int h, lv_color_t c) {
    lv_obj_set_size(o, w, h);
    lv_obj_set_style_radius(o, LV_RADIUS_CIRCLE, 0);
    lv_obj_set_style_bg_color(o, c, 0);
    lv_obj_set_style_bg_opa(o, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(o, 0, 0);
    lv_obj_set_style_pad_all(o, 0, 0);
    lv_obj_clear_flag(o, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
}

static int mf_ring(int d) {
    return mf_scale(d, 6, 2);
}

// An eye `h` tall, kept on the eyes' line (the box's d / 2, and a little lower on the new head).
static void mf_eye_h_cb(void *obj, int32_t h) {
    lv_obj_t *e = (lv_obj_t *)obj;
    const mini_face_t *f = (const mini_face_t *)lv_obj_get_user_data(e);
    if (!f) return;
    const int line = f->new_look ? f->d * 3 / 5 : f->d / 2;
    lv_obj_set_height(e, (lv_coord_t)h);
    lv_obj_set_y(e, (lv_coord_t)(line - h / 2));
}

static lv_obj_t *mf_eye(const mini_face_t *f, int i) {
    return f->new_look ? f->light[i] : f->eye[i];
}
static int mf_open_h(const mini_face_t *f) {
    return f->new_look ? f->d / 2 : f->open_h;
}

static void mf_anim_eyes(mini_face_t *f, int32_t from, int32_t to, uint16_t t,
                         uint16_t playback, uint32_t delay) {
    for (int i = 0; i < 2; i++) {
        lv_obj_t *eye = mf_eye(f, i);
        if (!eye) continue;
        lv_anim_del(eye, mf_eye_h_cb);
        lv_anim_t a;
        lv_anim_init(&a);
        lv_anim_set_var(&a, eye);
        lv_anim_set_exec_cb(&a, mf_eye_h_cb);
        lv_anim_set_values(&a, from, to);
        lv_anim_set_time(&a, t);
        lv_anim_set_playback_time(&a, playback);
        lv_anim_set_delay(&a, delay);
        lv_anim_set_path_cb(&a, lv_anim_path_ease_in_out);
        lv_anim_start(&a);
    }
}

void mini_face_build(mini_face_t *f, lv_obj_t *parent, int d, bool mouth) {
    if (d < 12) d = 12;
    if (d > MF_BIG) d = MF_BIG;
    f->d = (int16_t)d;
    f->open_h = (int16_t)d;
    f->next_blink_ms = 0;
    f->mouth = NULL;
    f->head = NULL;
    f->new_look = false;
    const int gap = d / 5;
    const int ring = mf_ring(d);
    const int line = mf_scale(d, 8, 2);         // the mouth's stroke
    const int mouth_d = d * 4 / 5;
    const int h = mouth ? d * 3 / 2 + line : d;

    f->box = lv_obj_create(parent);
    lv_obj_set_size(f->box, 2 * d + gap, h);
    lv_obj_set_style_bg_opa(f->box, LV_OPA_TRANSP, 0);
    lv_obj_set_style_border_width(f->box, 0, 0);
    lv_obj_set_style_pad_all(f->box, 0, 0);
    lv_obj_set_style_radius(f->box, 0, 0);
    lv_obj_clear_flag(f->box, LV_OBJ_FLAG_SCROLLABLE | LV_OBJ_FLAG_CLICKABLE);
    lv_obj_add_flag(f->box, LV_OBJ_FLAG_HIDDEN);

    // Inside a socket, as on the big face: the iris, the pupil, then the two glints.
    // A child is placed from inside the socket's ring, so the ring's width comes off.
    const int iris = mf_scale(d, 78, 6);
    const int pw = mf_scale(d, 52, 4), ph = mf_scale(d, 47, 4);
    const int g1 = mf_scale(d, 29, 3), g2 = mf_scale(d, 9, 1);
    for (int i = 0; i < 2; i++) {
        lv_obj_t *eye = lv_obj_create(f->box);
        mf_circle(eye, d, d, MF_SOCKET);
        lv_obj_set_pos(eye, i ? d + gap : 0, 0);
        lv_obj_set_style_border_color(eye, MF_CYAN, 0);
        lv_obj_set_style_border_opa(eye, 224, 0);
        lv_obj_set_style_border_width(eye, ring, 0);
        lv_obj_set_user_data(eye, f);

        lv_obj_t *ir = lv_obj_create(eye);
        mf_circle(ir, iris, iris, lv_color_hex(MF_IRIS));
        lv_obj_set_pos(ir, (d - iris) / 2 - ring, (d - iris) / 2 - ring);
        // Light at the top, deep at the bottom, as on the big face.
        lv_obj_set_style_bg_color(ir, lv_color_mix(MF_WHITE, lv_color_hex(MF_IRIS), 100), 0);
        lv_obj_set_style_bg_grad_color(ir,
            lv_color_mix(lv_color_hex(0x000000), lv_color_hex(MF_IRIS), 110), 0);
        lv_obj_set_style_bg_grad_dir(ir, LV_GRAD_DIR_VER, 0);

        lv_obj_t *pu = lv_obj_create(eye);
        mf_circle(pu, pw, ph, MF_PUPIL);
        lv_obj_set_pos(pu, (d - pw) / 2 - ring, (d - ph) / 2 - ring);

        lv_obj_t *gl = lv_obj_create(eye);
        mf_circle(gl, g1, g1, MF_WHITE);
        lv_obj_set_style_bg_opa(gl, 209, 0);
        const int off = mf_scale(d, 21, 1);
        lv_obj_set_pos(gl, d / 2 - off - g1 / 2 - ring, d / 2 - off - g1 / 2 - ring);
        lv_obj_t *gl2 = lv_obj_create(eye);
        mf_circle(gl2, g2, g2, MF_WHITE);
        lv_obj_set_style_bg_opa(gl2, 66, 0);
        lv_obj_set_pos(gl2, d / 2 + mf_scale(d, 16, 1) - g2 / 2 - ring,
                       d / 2 + mf_scale(d, 18, 1) - g2 / 2 - ring);

        f->eye[i] = eye;
        f->pupil[i] = pu;
    }

    if (mouth) {
        // Her thin smile: the bottom of a circle, its lowest point at 1.5 d.
        lv_obj_t *m = lv_arc_create(f->box);
        lv_obj_set_size(m, mouth_d, mouth_d);
        lv_obj_set_pos(m, (2 * d + gap - mouth_d) / 2, d * 3 / 2 - mouth_d + line / 2);
        lv_arc_set_bg_angles(m, 0, 0);
        lv_arc_set_angles(m, 50, 130);
        lv_obj_set_style_arc_color(m, MF_CYAN, LV_PART_INDICATOR);
        lv_obj_set_style_arc_opa(m, 140, LV_PART_INDICATOR);
        lv_obj_set_style_arc_width(m, line, LV_PART_INDICATOR);
        lv_obj_set_style_arc_rounded(m, true, LV_PART_INDICATOR);
        lv_obj_set_style_arc_width(m, 0, LV_PART_MAIN);
        lv_obj_remove_style(m, NULL, LV_PART_KNOB);
        lv_obj_clear_flag(m, LV_OBJ_FLAG_CLICKABLE);
        f->mouth = m;
    }
}

static void mf_show(lv_obj_t *o, bool shown) {
    if (!o) return;
    if (shown) lv_obj_clear_flag(o, LV_OBJ_FLAG_HIDDEN);
    else lv_obj_add_flag(o, LV_OBJ_FLAG_HIDDEN);
}

// The new look's: her head as wide as the box, two upright eyes in it.
static void mf_build_head(mini_face_t *f) {
    const int w = lv_obj_get_style_width(f->box, 0), d = f->d, rim = mf_ring(d);
    f->head = lv_obj_create(f->box);
    mf_circle(f->head, w, d * 7 / 5, MF_HEAD);
    lv_obj_set_pos(f->head, 0, 0);
    lv_obj_set_style_bg_grad_color(f->head, MF_HEAD_LOW, 0);
    lv_obj_set_style_bg_grad_dir(f->head, LV_GRAD_DIR_VER, 0);
    lv_obj_set_style_border_color(f->head, MF_RIM, 0);
    lv_obj_set_style_border_width(f->head, rim, 0);
    for (int i = 0; i < 2; i++) {
        lv_obj_t *eye = lv_obj_create(f->head);
        mf_circle(eye, d / 4, d / 2, MF_LIGHT);
        lv_obj_set_x(eye, w / 2 + (i ? 1 : -1) * d * 7 / 20 - d / 8 - rim);
        lv_obj_set_user_data(eye, f);
        f->light[i] = eye;
    }
}

void mini_face_dress(mini_face_t *f, bool new_look) {
    if (!f->box || f->new_look == new_look) return;
    f->new_look = new_look;
    if (new_look && !f->head) mf_build_head(f);
    mf_show(f->head, new_look);
    mf_show(f->eye[0], !new_look);
    mf_show(f->eye[1], !new_look);
    mf_show(f->mouth, !new_look);
}

void mini_face_open(mini_face_t *f, uint32_t delay_ms) {
    if (!f->box) return;
    mf_eye_h_cb(mf_eye(f, 0), MF_SHUT_H);
    mf_eye_h_cb(mf_eye(f, 1), MF_SHUT_H);
    mf_anim_eyes(f, MF_SHUT_H, mf_open_h(f), 220, 0, delay_ms);
}

void mini_face_close(mini_face_t *f) {
    if (!f->box) return;
    mf_anim_eyes(f, lv_obj_get_height(mf_eye(f, 0)), MF_SHUT_H, 180, 0, 0);
}

void mini_face_look(mini_face_t *f, int dx, int dy) {
    if (!f->box) return;
    const int reach = mf_scale(f->d, 21, 1);
    if (dx > reach) dx = reach;
    if (dx < -reach) dx = -reach;
    if (dy > reach) dy = reach;
    if (dy < -reach) dy = -reach;
    for (int i = 0; i < 2; i++) {
        lv_obj_t *looks = f->new_look ? f->light[i] : f->pupil[i];
        lv_obj_set_style_translate_x(looks, (lv_coord_t)dx, 0);
        lv_obj_set_style_translate_y(looks, (lv_coord_t)dy, 0);
    }
}

void mini_face_tick(mini_face_t *f, int64_t now_ms) {
    if (!f->box || lv_obj_has_flag(f->box, LV_OBJ_FLAG_HIDDEN)) return;
    if (f->next_blink_ms == 0) f->next_blink_ms = now_ms + 1500;
    if (now_ms < f->next_blink_ms) return;
    const uint16_t speed = 70 + (uint16_t)(esp_random() % 45);
    mf_anim_eyes(f, mf_open_h(f), MF_SHUT_H, speed, speed, 0);
    f->next_blink_ms = now_ms + 2200 + (int64_t)(esp_random() % 2600);
}

#endif  // ENABLE_FACE

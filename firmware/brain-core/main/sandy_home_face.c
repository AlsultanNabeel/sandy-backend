// Her face: two upright eyes that become a line or squeeze shut, and now and then a blush, a tear,
// a yawn, glasses. No mouth: her voice is light from where one would be.

#include "sandy_home_priv.h"

#define EYES_Y 0.012f
#define EYES_X 0.092f

// The front of her head at a point of it (units from its middle, x right, y up).
static home_vec_t front(const home_frame_t *f, float x, float y) {
    const float a = x / f->head_size.x, b = y / f->head_size.y;
    return home_head_point(f, x, y, f->head_size.z * h_root(h_max(1 - a * a - b * b, 0.02f)));
}

static home_piece_t piece(float ax, float ay, float bx, float by) {
    const float dx = bx - ax, dy = by - ay;
    return (home_piece_t){ ax, ay, dx, dy, 1 / h_max(dx * dx + dy * dy, 1e-9f) };
}

static void eye_frame(home_eye_at_t *e, const home_frame_t *f, int h) {
    const home_eye_t *now = &f->eye[h];
    const float side = h ? 1 : -1;
    const float x = side * (EYES_X - 0.032f * f->cross) + 0.034f * f->gaze, step = 0.02f;
    const home_at_t at = home_project(f, front(f, x, EYES_Y));
    const home_at_t right = home_project(f, front(f, x + step, EYES_Y));
    const home_at_t up = home_project(f, front(f, x, EYES_Y + step));
    const float ax = (right.x - at.x) / step, ay = (right.y - at.y) / step;
    const float bx = (up.x - at.x) / step, by = (up.y - at.y) / step, det = ax * by - ay * bx;
    // Seen from behind, or from so far to the side that there is nothing of it to see.
    e->there = det < -0.12f * at.m * at.m;
    if (!e->there) return;
    e->x = at.x;
    e->y = at.y;
    const float size = h_max(now->size, 0.01f), over = 1 / (det * size);
    e->ix = side * by * over;
    e->iy = -side * bx * over;
    e->jx = -ay * over;
    e->jy = ax * over;
    e->to_px = size * at.m;
    e->half = 0.036f * now->open * (1 - 0.25f * f->round);
    e->thick = h_mix(0.0225f, 0.0345f, f->round);
    e->line = h_smooth(0.25f, 0.75f, now->line);
    e->side = h_smooth(0.25f, 0.75f, now->side);
    float last_x = 0, last_y = f->bend * 0.55f;
    for (int i = 0; i < EYE_ROOF; i++) {
        const float k = (float)(i + 1) / EYE_ROOF;
        const float to_x = k * 0.047f, to_y = f->bend * (0.55f - h_mix(k * k, k, f->sharp));
        e->roof[i] = piece(last_x, last_y, to_x, to_y);
        last_x = to_x;
        last_y = to_y;
    }
    e->shut = piece(-0.034f, 0, 0.036f, 0.036f);
    e->lid = h_mix(0.075f, 0.004f, f->lid);
    e->slant = f->lid > 0.01f ? f->slant : 0;
    const bool pill = e->line <= 0 && e->side <= 0;
    const float x1 = pill ? e->thick : 0.062f, y1 = h_max(e->half + e->thick, pill ? 0 : 0.050f + 0.5f * fabsf(f->bend));
    const float c = fabsf(cosf(f->tilt)), s = fabsf(sinf(f->tilt));   // on its side with her head
    e->wide = (x1 * c + y1 * s) * e->to_px;
    e->high = (y1 * c + x1 * s) * e->to_px;
}

void home_face_frame(home_paint_t *p) {
    for (int h = 0; h < 2; h++) eye_frame(&p->eye[h], &p->f, h);
}

// The square of the distance to a piece of a line.
static float to_piece(float x, float y, const home_piece_t *k) {
    const float rx = x - k->x, ry = y - k->y;
    const float h = h_clamp((rx * k->dx + ry * k->dy) * k->over_len, 0, 1);
    const float qx = rx - k->dx * h, qy = ry - k->dy * h;
    return qx * qx + qy * qy;
}

float home_eye_distance(const home_eye_at_t *e, float px, float py) {
    const float dx = px - e->x, dy = py - e->y;
    const float x = e->ix * dx + e->iy * dy, y = e->jx * dx + e->jy * dy;
    float d = 0;
    if (e->line < 1) {   // the pill, under its lid
        const float up = h_max(fabsf(y) - e->half, 0);
        d = h_max(h_long(x, up) - e->thick, y - e->lid + e->slant * (x + 0.006f));
    }
    if (e->line > 0) {
        float b = 9;
        const float ax = fabsf(x);
        for (int i = 0; i < EYE_ROOF; i++) b = h_min(b, to_piece(ax, y, &e->roof[i]));
        d = h_mix(d, h_root(b) - 0.0118f, e->line) + 0.020f * (1 - fabsf(2 * e->line - 1));
    }
    if (e->side > 0) {
        const float c = h_root(to_piece(x, fabsf(y), &e->shut)) - 0.0125f;
        d = h_mix(d, c, e->side) + 0.020f * (1 - fabsf(2 * e->side - 1));
    }
    return d * e->to_px;
}

// ─── The shapes on her face, clipped to her head ───

typedef struct { home_at_t at; float c, s; } face_at_t;   // a point of her face, and how level is there

static face_at_t face_at(const home_frame_t *f, float x, float y) {
    const home_at_t a = home_project(f, front(f, x, y)), b = home_project(f, front(f, x + 0.03f, y));
    const float dx = b.x - a.x, dy = b.y - a.y, l = h_max(h_long(dx, dy), 0.01f);
    return (face_at_t){ a, dx / l, dy / l };
}

static home_shape_t *on_face(home_paint_t *p, home_rgb_t c, float alpha, float halo) {
    home_shape_t *s = home_shape(p, c, alpha, halo);
    s->flags = SH_CLIP;
    return s;
}

static void voice(home_paint_t *p) {
    const home_frame_t *f = &p->f;
    if (f->talk < 0.02f) return;
    // It swells and brightens with every word, and sinks to an ember between them.
    const float loud = h_clamp(0.34f + 0.75f * f->voice + 0.45f * f->said[0], 0, 1);
    const float v = f->talk * h_mix(0.34f, loud, h_smooth(0.02f, 0.12f, f->voice));
    const face_at_t a = face_at(f, 0, H_LIPS_Y);
    const float m = a.at.m, wide = 1 / (1.35f * 1.35f);
    const float far = 1 / (0.0100f * m * m), close = 1 / ((0.0011f + 0.0022f * v) * m * m);
    on_face(p, (home_rgb_t){ 0.03f, 0.15f, 0.25f }, v * 0.80f, 0)->flags |= SH_LIGHT;
    STROKE(p, ST_BLOB, a.at.x, a.at.y, far * wide, far);
    on_face(p, (home_rgb_t){ 0.30f, 0.34f, 0.18f }, v, 0)->flags |= SH_LIGHT;
    STROKE(p, ST_BLOB, a.at.x, a.at.y, close * wide, close);
    const float r = (0.007f + 0.015f * v) * m;
    on_face(p, (home_rgb_t){ 0.96f, 1, 1 }, v, 0.25f);
    STROKE(p, ST_ELLIPSE, a.at.x, a.at.y, r * 1.35f, r, a.c, a.s);
}

static void glasses(home_paint_t *p, float on) {
    const home_frame_t *f = &p->f;
    const float y = 0.006f + 0.20f * (1 - on), alpha = h_smooth(0, 0.35f, on);
    for (int pass = 0; pass < 2; pass++) {   // the frame's light, then the dark glass in it
        const float in = pass ? 0.0065f : 0;
        on_face(p, pass ? (home_rgb_t){ 0.02f, 0.06f, 0.20f } : (home_rgb_t){ 0.35f, 0.78f, 1 }, alpha, 0);
        for (int h = 0; h < 2; h++) {
            const float side = h ? 1 : -1;
            const face_at_t a = face_at(f, side * 0.092f, y);
            STROKE(p, ST_BOX, a.at.x, a.at.y, (0.078f - in) * a.at.m, (0.058f - in) * a.at.m, a.c, a.s, 0.034f * a.at.m);
            if (pass) continue;
            const face_at_t b = face_at(f, side * 0.15f, y + 0.030f), c = face_at(f, side * 0.27f, y + 0.038f);
            STROKE(p, ST_LINE, b.at.x, b.at.y, c.at.x, c.at.y, 0.008f * b.at.m, 0.008f * b.at.m);
        }
        if (pass) continue;
        const face_at_t l = face_at(f, -0.03f, y + 0.026f), r = face_at(f, 0.03f, y + 0.026f);
        STROKE(p, ST_LINE, l.at.x, l.at.y, r.at.x, r.at.y, 0.008f * l.at.m, 0.008f * l.at.m);
    }
    on_face(p, (home_rgb_t){ 0.40f, 0.60f, 0.80f }, alpha * 0.6f, 0);
    for (int h = 0; h < 2; h++) {
        const float x = h ? 0.092f : -0.092f;
        const face_at_t a = face_at(f, x + 0.030f, y - 0.022f), b = face_at(f, x - 0.024f, y + 0.030f);
        STROKE(p, ST_LINE, a.at.x, a.at.y, b.at.x, b.at.y, 0.8f, 0.8f);
    }
}

void home_face_shapes(home_paint_t *p) {
    const home_frame_t *f = &p->f;
    voice(p);
    for (int h = 0; h < 2 && f->blush > 0.02f; h++) {
        const float side = h ? 1 : -1;
        const face_at_t a = face_at(f, side * 0.168f, -0.052f);
        const float m = a.at.m * a.at.m;
        on_face(p, (home_rgb_t){ 1, 0.22f, 0.25f }, f->blush * 0.85f, 0)->flags |= SH_LIGHT;
        STROKE(p, ST_BLOB, a.at.x, a.at.y, 1 / (0.0011f * m), 1 / (0.00046f * m));
        on_face(p, (home_rgb_t){ 1, 0.72f, 0.90f }, f->blush * 0.9f, 0);
        for (int i = -1; i <= 1; i++) {
            const face_at_t s = face_at(f, side * (0.168f - 0.003f + 0.019f * (float)i), -0.062f);
            const face_at_t e = face_at(f, side * (0.168f + 0.005f + 0.019f * (float)i), -0.040f);
            STROKE(p, ST_LINE, s.at.x, s.at.y, e.at.x, e.at.y, 0.8f, 0.8f);
        }
    }
    // Under the glasses her eyes are only their light.
    const float see = 1 - h_smooth(0.6f, 0.95f, f->glasses);
    for (int h = 0; h < 2; h++) {
        if (!p->eye[h].there || see <= 0) continue;
        on_face(p, (home_rgb_t){ 0.95f, 0.995f, 1 }, see, 0)->halo = (home_rgb_t){ 0.05f, 0.17f, 0.20f };
        STROKE(p, ST_EYE, (float)h);
    }
    if (f->mouth > 0.02f) {
        const face_at_t a = face_at(f, 0, -0.092f);
        const float ry = (0.036f * f->mouth + 0.004f) * a.at.m, rx = 0.030f * a.at.m;
        on_face(p, (home_rgb_t){ 0.18f, 0.55f, 0.80f }, f->mouth, 0);
        STROKE(p, ST_ELLIPSE, a.at.x, a.at.y, rx + 1.5f, ry + 1.5f, a.c, a.s);
        on_face(p, (home_rgb_t){ 0.005f, 0.05f, 0.19f }, 1, 0);
        STROKE(p, ST_ELLIPSE, a.at.x, a.at.y, rx, ry, a.c, a.s);
    }
    if (f->tear > 0.02f) {
        const float k = h_fract(f->time * 0.22f);
        const face_at_t a = face_at(f, -0.112f, h_mix(-0.035f, -0.118f, k));
        const float r = 0.0125f * a.at.m;
        on_face(p, (home_rgb_t){ 0.72f, 0.95f, 1 }, f->tear * h_smooth(0, 0.12f, k) * h_smooth(1, 0.80f, k), 0);
        STROKE(p, ST_LINE, a.at.x, a.at.y, a.at.x + a.s * r * 1.6f, a.at.y - a.c * r * 1.6f, r, 0.2f);
    }
    if (f->glasses > 0.02f) glasses(p, f->glasses);
}

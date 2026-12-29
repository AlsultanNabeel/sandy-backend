// What she holds, one thing at a time, the blanket over her, and what she draws on her wall.
// A thing lights up from its bottom to its top and goes out from the top down.

#include "sandy_home_priv.h"

// Where the thing is, in its own units: x right, y up, turned with her hand.
static home_spot_t held(const home_paint_t *p) {
    const home_frame_t *f = &p->f;
    const home_at_t a = home_project(f, (home_vec_t){ f->prop_x, f->prop_y, f->prop_z }), *h = &p->body.head;
    return home_spot((a.x - h->x) / h->m, (h->y - a.y) / h->m, f->prop_turn, f->prop_size * a.m / h->m);
}

static home_shape_t *part(home_paint_t *p, home_rgb_t top, home_rgb_t bottom, uint8_t flags) {
    home_shape_t *s = home_shape(p, top, 1, 0);
    s->bottom = bottom;
    s->flags = flags;
    return s;
}
static home_shape_t *mark(home_paint_t *p, home_rgb_t c, float alpha) {
    home_shape_t *s = home_shape(p, c, alpha, 0);
    s->flags = SH_CLIP;
    return s;
}

// Only what is under the line of light; `high`: half the thing's height.
static void lit(home_paint_t *p, const home_spot_t *o, float high) {
    if (p->f.prop_shown >= 0.995f) return;
    const home_at_t a = home_spot_px(p, o, 0, h_mix(-high - 0.01f, high + 0.02f, p->f.prop_shown));
    STROKE(p, ST_CUT, -o->s, -o->c, -o->s * a.x - o->c * a.y);
}

static void box(home_paint_t *p, const home_spot_t *o, float x, float y, float hw, float hh, float turn, float round) {
    const home_at_t a = home_spot_px(p, o, x, y);
    const float c = cosf(turn), s = sinf(turn);
    STROKE(p, ST_BOX, a.x, a.y, hw * a.m, hh * a.m, o->c * c - o->s * s, -(o->s * c + o->c * s), round * a.m);
}

static void heart(home_paint_t *p, const home_spot_t *o) {
    part(p, (home_rgb_t){ 1, 0.50f, 0.93f }, (home_rgb_t){ 0.80f, 0.32f, 0.70f }, SH_KEEP);
    home_heart(p, o, 0.240f, 1);
    lit(p, o, 0.13f);
    const home_at_t a = home_spot_px(p, o, -0.045f, 0.045f);
    mark(p, (home_rgb_t){ 0.02f, 0.16f, 0.08f }, 1)->flags |= SH_LIGHT;
    STROKE(p, ST_BLOB, a.x, a.y, 1 / (0.0040f * a.m * a.m), 1 / (0.0040f * a.m * a.m));
}

static void pillow(home_paint_t *p, const home_spot_t *o) {
    part(p, (home_rgb_t){ 0.55f, 0.78f, 1 }, (home_rgb_t){ 0.22f, 0.44f, 0.88f }, SH_KEEP);
    box(p, o, 0, 0, 0.190f, 0.104f, 0, 0.040f);
    for (int i = 0; i < 4; i++) {   // its corners stand out
        const float x = i & 1 ? 1 : -1, y = i & 2 ? 1 : -1;
        home_line(p, o, x * 0.140f, y * 0.060f, x * 0.208f, y * 0.124f, 0.050f, 0.006f);
    }
    lit(p, o, 0.16f);
}

static void book(home_paint_t *p, const home_spot_t *o) {
    const float lean = 0.14f;
    part(p, (home_rgb_t){ 0.80f, 0.97f, 1 }, (home_rgb_t){ 0.72f, 0.93f, 1 }, SH_KEEP);
    box(p, o, -0.068f, 0.010f, 0.069f, 0.064f, -lean, 0.004f);
    box(p, o, 0.068f, 0.010f, 0.069f, 0.064f, lean, 0.004f);
    lit(p, o, 0.10f);
    home_shape_t *s = mark(p, (home_rgb_t){ 0.06f, 0.24f, 0.66f }, 1);
    s->bottom = (home_rgb_t){ 0.18f, 0.44f, 0.84f };
    box(p, o, -0.068f, 0.012f, 0.060f, 0.054f, -lean, 0.002f);
    box(p, o, 0.068f, 0.012f, 0.060f, 0.054f, lean, 0.002f);
    mark(p, (home_rgb_t){ 0.75f, 0.94f, 1 }, 0.9f);
    for (int i = 0; i < 2; i++) {
        const float side = i ? 1 : -1;
        const home_at_t a = home_spot_px(p, o, side * 0.066f, -0.010f);
        STROKE(p, ST_HEART, a.x, a.y, 0.045f * a.m, 1, 0);
    }
}

static void laptop(home_paint_t *p, const home_spot_t *o) {
    part(p, (home_rgb_t){ 0.62f, 0.86f, 1 }, (home_rgb_t){ 0.70f, 0.92f, 1 }, SH_KEEP);
    box(p, o, 0, 0.045f, 0.163f, 0.103f, 0, 0.008f);
    box(p, o, 0, -0.061f, 0.165f, 0.008f, 0, 0.005f);
    lit(p, o, 0.16f);
    home_shape_t *s = mark(p, (home_rgb_t){ 0.30f, 0.24f, 0.88f }, 1);
    s->bottom = (home_rgb_t){ 0.10f, 0.12f, 0.54f };
    box(p, o, 0, 0.045f, 0.156f, 0.096f, 0, 0.004f);
    mark(p, (home_rgb_t){ 0.86f, 0.98f, 1 }, 1);
    const home_at_t a = home_spot_px(p, o, 0, 0.045f), b = home_spot_px(p, o, 0, 0.026f);
    STROKE(p, ST_RING, a.x, a.y, 0.036f * a.m, 0.0040f * a.m);
    STROKE(p, ST_HEART, b.x, b.y, 0.034f * b.m, 1, 0);
}

static void lantern(home_paint_t *p, const home_spot_t *o) {
    const home_rgb_t gold = { 1, 0.80f, 0.36f }, dark = { 0.88f, 0.58f, 0.18f };
    const home_at_t ring = home_spot_px(p, o, 0, 0.126f), a = home_spot_px(p, o, 0, 0);
    part(p, gold, dark, 0)->halo = (home_rgb_t){ 0.22f, 0.14f, 0.04f };
    STROKE(p, ST_RING, ring.x, ring.y, 0.017f * a.m, 0.0045f * a.m);
    lit(p, o, 0.15f);
    part(p, gold, dark, SH_KEEP);
    home_line(p, o, 0, 0.066f, 0, 0.112f, 0.050f, 0.005f);
    home_line(p, o, -0.036f, 0.060f, -0.050f, -0.060f, 0.006f, 0.006f);
    box(p, o, 0, 0, 0.044f, 0.062f, 0, 0.004f);
    box(p, o, 0, -0.068f, 0.058f, 0.011f, 0, 0.004f);
    lit(p, o, 0.15f);
    const float flame = 0.85f + 0.15f * sinf(p->f.time * 7);
    home_shape_t *s = mark(p, (home_rgb_t){ 1, 0.72f, 0.30f }, 1);
    s->bottom = (home_rgb_t){ 1, 0.80f, 0.42f };
    for (int i = -1; i <= 1; i++) box(p, o, 0.027f * (float)i, 0, 0.0105f, 0.050f, 0, 0.003f);
    mark(p, (home_rgb_t){ 0.25f, 0.24f, 0.40f }, flame)->flags |= SH_LIGHT;
    STROKE(p, ST_BLOB, a.x, a.y, 1 / (0.0030f * a.m * a.m), 1 / (0.0014f * a.m * a.m));
}

static void glass(home_paint_t *p, const home_spot_t *o) {
    part(p, (home_rgb_t){ 0.60f, 0.55f, 1 }, (home_rgb_t){ 0.50f, 0.45f, 1 }, 0);
    home_line(p, o, 0.036f, -0.071f, 0.068f, -0.134f, 0.0135f, 0.0135f);
    lit(p, o, 0.17f);
    const home_at_t a = home_spot_px(p, o, 0, 0);
    part(p, (home_rgb_t){ 0.20f, 0.46f, 0.88f }, (home_rgb_t){ 0.12f, 0.36f, 0.80f }, SH_KEEP)->alpha = 0.92f;
    home_dot(p, o, 0, 0, 0.058f);
    lit(p, o, 0.17f);
    mark(p, (home_rgb_t){ 0.55f, 0.86f, 1 }, 0.6f);
    home_line(p, o, -0.045f, -0.036f, 0.018f, 0.052f, 0.010f, 0.010f);
    part(p, (home_rgb_t){ 0.86f, 0.97f, 1 }, (home_rgb_t){ 0.86f, 0.97f, 1 }, 0);
    STROKE(p, ST_RING, a.x, a.y, 0.061f * a.m, 0.0095f * a.m);
    lit(p, o, 0.17f);
}

static void page(home_paint_t *p, const home_spot_t *o) {
    part(p, (home_rgb_t){ 0.95f, 1, 1 }, (home_rgb_t){ 0.62f, 0.88f, 1 }, SH_KEEP);
    box(p, o, 0, 0, 0.098f, 0.128f, 0, 0.005f);
    lit(p, o, 0.15f);
    mark(p, (home_rgb_t){ 0.06f, 0.32f, 0.86f }, 1);
    home_line(p, o, -0.066f, 0.078f, 0.020f, 0.078f, 0.0105f, 0.0105f);
    for (int i = 0; i < 4; i++) {
        const float y = 0.022f - 0.034f * (float)i, end = i == 3 ? 0.010f : 0.066f - 0.022f * (float)(i % 2);
        home_line(p, o, -0.066f, y, end, y, 0.0068f, 0.0068f);
    }
}

void home_held_shapes(home_paint_t *p) {
    if (p->f.prop_shown < 0.01f || p->f.prop == PROP_BLANKET) return;
    static void (*const DRAW[])(home_paint_t *, const home_spot_t *) = {
        [PROP_HEART] = heart, [PROP_PILLOW] = pillow, [PROP_BOOK] = book, [PROP_LAPTOP] = laptop,
        [PROP_LANTERN] = lantern, [PROP_GLASS] = glass, [PROP_PAGE] = page,
    };
    const home_spot_t o = held(p);
    if (p->f.prop < sizeof(DRAW) / sizeof(DRAW[0]) && DRAW[p->f.prop]) DRAW[p->f.prop](p, &o);
}

// A blanket over all of her, up to her nose: it rises from the floor.
void home_blanket_shapes(home_paint_t *p) {
    const home_frame_t *f = &p->f;
    if (f->prop != PROP_BLANKET || f->prop_shown < 0.01f) return;
    const home_vec_t low = { f->base.x, 0.030f, f->base.z }, high = { f->neck.x, 0.40f, f->neck.z };
    const home_at_t a = home_project(f, low), b = home_project(f, high);
    const float edge = home_project(f, (home_vec_t){ 0, h_mix(-0.03f, 0.405f, f->prop_shown), 0 }).y;
    const float floor = home_project(f, (home_vec_t){ 0, -0.012f, 0.10f }).y, m = b.m, wave = 19 / m;
    const float from = 1 - b.x * wave, amount = 0.010f * f->prop_shown * m;

    home_shape_t *s = part(p, (home_rgb_t){ 0.27f, 0.22f, 0.74f }, (home_rgb_t){ 0.16f, 0.12f, 0.52f }, SH_KEEP);
    STROKE(p, ST_LINE, a.x, a.y, b.x, b.y, 0.245f * m, 0.190f * m);
    const home_at_t h = p->body.head;
    STROKE(p, ST_ELLIPSE, h.x, h.y, (f->head_size.x + 0.012f) * m, (f->head_size.y + 0.012f) * m, cosf(f->tilt), -sinf(f->tilt));
    STROKE(p, ST_WAVE, edge, amount, wave, from);
    STROKE(p, ST_CUT, 0, 1, floor);
    if (edge > (float)s->box.y1) s->box.y1 = (int16_t)(edge - 3);

    mark(p, (home_rgb_t){ 0.42f, 0.38f, 0.92f }, 0.6f);
    for (int i = 0; i < 5; i++) {
        STROKE(p, ST_WAVY, edge + (0.075f + 0.085f * (float)i) * m, 0.012f * m, 22 / m, from, 0.0045f * m);
    }
    mark(p, (home_rgb_t){ 1, 0.93f, 0.72f }, 1);
    for (int row = 0; row < 4; row++) {
        for (int i = -2; i <= 2; i++) {
            const float x = ((float)i + (row % 2 ? 0.5f : 0)) * 0.105f, y = 0.045f + 0.095f * (float)row;
            STROKE(p, ST_STAR, b.x + x * m, edge + y * m, 0.021f * m, 1, 0, 0);
        }
    }
    mark(p, (home_rgb_t){ 0.80f, 0.94f, 1 }, 1);
    STROKE(p, ST_WAVY, edge + 0.010f * m, amount, wave, from, 0.011f * m);
}

// ─── Her wall ───

void home_wall_shapes(home_paint_t *p) {
    const home_frame_t *f = &p->f;
    int n;
    const home_point_t *line = home_drawing(f->drawing, &n);
    if (!line || f->ink_light < 0.01f) return;
    // A hand's length in front of the place she draws from, so her hand is where the line ends.
    const home_at_t o = home_project_room(-0.20f, -0.55f, -0.50f + HOME_SIZE * 0.15f);
    for (uint8_t pen = 1; pen <= 2; pen++) {
        home_shape(p, pen == 1 ? (home_rgb_t){ 0.80f, 0.96f, 1 } : (home_rgb_t){ 0.36f, 1, 0.66f }, f->ink_light, 0)
            ->halo = pen == 1 ? (home_rgb_t){ 0.08f, 0.20f, 0.29f } : (home_rgb_t){ 0.05f, 0.29f, 0.16f };
        float left = f->ink;
        for (int i = 1; i < n && left > 0; i++) {
            const home_point_t *a = &line[i - 1], *b = &line[i];
            const float l = h_long(b->x - a->x, b->y - a->y), k = h_min(left / h_max(l, 1e-4f), 1);
            left -= l;
            if (b->pen != pen) continue;
            const float r = (pen == 1 ? 0.0085f : 0.0135f) * o.m;
            STROKE(p, ST_LINE, o.x + a->x * o.m, o.y - a->y * o.m, o.x + h_mix(a->x, b->x, k) * o.m,
                   o.y - h_mix(a->y, b->y, k) * o.m, r, r);
        }
    }
}

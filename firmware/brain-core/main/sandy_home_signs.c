// The signs beside her head, one at a time, and her hats. Drawn flat, in units around the middle
// of her head; numbers and colours are the design's (light-home/src/sandy-draw.js, sign_ and hat_).

#include "sandy_home_priv.h"

#define N(a) ((int)(sizeof(a) / sizeof((a)[0])))

home_spot_t home_spot(float x, float y, float turn, float size) {
    return (home_spot_t){ x, y, cosf(turn), sinf(turn), size };
}

home_at_t home_spot_px(const home_paint_t *p, const home_spot_t *o, float x, float y) {
    const home_at_t *h = &p->body.head;
    const float ux = o->x + o->k * (o->c * x - o->s * y), uy = o->y + o->k * (o->s * x + o->c * y);
    return (home_at_t){ h->x + ux * h->m, h->y - uy * h->m, o->k * h->m, 0 };
}

void home_line(home_paint_t *p, const home_spot_t *o, float ax, float ay, float bx, float by, float ra, float rb) {
    const home_at_t a = home_spot_px(p, o, ax, ay), b = home_spot_px(p, o, bx, by);
    STROKE(p, ST_LINE, a.x, a.y, b.x, b.y, ra * a.m, rb * a.m);
}
void home_dot(home_paint_t *p, const home_spot_t *o, float x, float y, float r) {
    const home_at_t a = home_spot_px(p, o, x, y);
    STROKE(p, ST_DOT, a.x, a.y, r * a.m);
}
// `middle`: where the arc's middle is, `half`: how far it goes to each side, in radians.
void home_arc(home_paint_t *p, const home_spot_t *o, float x, float y, float r, float w, float middle, float half) {
    const home_at_t a = home_spot_px(p, o, x, y);
    const float c = cosf(middle), s = sinf(middle);
    STROKE(p, ST_ARC, a.x, a.y, r * a.m, w * a.m, o->c * c - o->s * s, -(o->s * c + o->c * s), cosf(half));
}
void home_heart(home_paint_t *p, const home_spot_t *o, float size, float round) {
    const home_at_t a = home_spot_px(p, o, 0, -0.55f * size);
    STROKE(p, ST_HEART, a.x, a.y, size * a.m + round, o->c, -o->s);
}
void home_star(home_paint_t *p, const home_spot_t *o, float r, float round) {
    const home_at_t a = home_spot_px(p, o, 0, 0);
    STROKE(p, ST_STAR, a.x, a.y, r * a.m, o->c, -o->s, round * a.m);
}
static void glint(home_paint_t *p, const home_spot_t *o, float r) {
    const home_at_t a = home_spot_px(p, o, 0, 0);
    if (r * a.m > 0.5f) STROKE(p, ST_GLINT, a.x, a.y, r * a.m, o->c, -o->s);
}
static void light(home_paint_t *p, float x, float y, home_rgb_t c, float amount, float fall) {
    const home_spot_t o = home_spot(x, y, 0, 1);
    const home_at_t a = home_spot_px(p, &o, 0, 0);
    home_shape(p, c, amount, 0)->flags = SH_LIGHT;
    STROKE(p, ST_BLOB, a.x, a.y, fall / (a.m * a.m), fall / (a.m * a.m));
}

// Something that comes and goes: how far along it is, and how much of it shows then.
static float comes(float k, float in, float out) { return h_smooth(0, in, k) * h_smooth(1, out, k); }

#define HALO 0.30f

typedef struct {
    home_paint_t *p;
    const home_frame_t *f;
    float t, k, pop, tilt;
    home_spot_t top;          // the usual place, up on the right
} sign_t;

static void short_rays(const sign_t *s, int n, float from, float step, float wide, float rx, float ry,
                       float beat, const float *length) {
    const home_spot_t o = home_spot(0, 0, s->tilt, 1);
    home_shape(s->p, H_WHITE, s->k, HALO);
    for (int i = 0; i < n; i++) {
        const float a = from + step * (float)i, g = 0.78f + 0.22f * sinf(s->t * beat + (float)i * 1.9f);
        const float vx = sinf(a) * wide, vy = cosf(a), l = h_long(vx, vy), far = length[i % 3] * g * s->k + 0.001f;
        const float x = vx * rx, y = vy * ry;
        home_line(s->p, &o, x, y, x + vx / l * far, y + vy / l * far, 0.0112f, 0.0112f);
    }
}
static void rays(const sign_t *s) {
    static const float LONG[] = { 0.074f, 0.050f, 0.074f };
    short_rays(s, 7, -1.08f, 0.36f, 1.22f, 0.285f, 0.232f, 9, LONG);
}
static void ticks(const sign_t *s) {
    static const float LONG[] = { 0.056f, 0.080f, 0.056f };
    short_rays(s, 3, -0.98f, 0.27f, 1.20f, 0.310f, 0.262f, 7, LONG);
}

static void rain(const sign_t *s) {
    const home_spot_t o = home_spot(0.235f, 0.335f + 0.006f * sinf(s->t * 1.3f), 0, 1.28f * s->pop);
    for (int i = 0; i < 5; i++) {
        const float x = (float)i - 2, k = h_fract(s->t * 0.85f + x * 0.37f), y = -0.052f - 0.115f * k;
        home_shape(s->p, (home_rgb_t){ 0.45f, 0.82f, 1 }, s->k * comes(k, 0.15f, 0.75f), HALO);
        home_line(s->p, &o, x * 0.036f, y, x * 0.036f - 0.004f, y - 0.022f, 0.0055f, 0.0055f);
    }
    home_shape_t *c = home_shape(s->p, (home_rgb_t){ 0.72f, 0.84f, 1 }, s->k, 0);
    c->bottom = (home_rgb_t){ 0.34f, 0.50f, 0.84f };
    home_dot(s->p, &o, -0.062f, -0.004f, 0.040f);
    home_dot(s->p, &o, 0.068f, -0.006f, 0.038f);
    home_dot(s->p, &o, -0.012f, 0.030f, 0.054f);
    home_dot(s->p, &o, 0.040f, 0.018f, 0.040f);
    home_line(s->p, &o, -0.050f, -0.024f, 0.055f, -0.024f, 0.020f, 0.020f);
}

static void dots(const sign_t *s) {
    const home_spot_t o = home_spot(0.375f, 0.170f, 0, 1.35f);
    const float w = fmodf(s->t * 0.8f, 1.5f);
    for (int i = 0; i < 3; i++) {
        const float k = w - (float)i * 0.28f, g = h_smooth(0, 0.18f, k) * h_smooth(1.5f, 1.3f, w);
        home_shape(s->p, H_WHITE, s->k * g, HALO);
        home_dot(s->p, &o, ((float)i - 1) * 0.062f, 0.012f * sinf(h_min(h_max(k, 0) * 7, 3.14f)), 0.0185f * h_max(g, 0.01f));
    }
}

static void hearts(const sign_t *s) {
    for (int i = 0; i < 5; i++) {
        const float n = (float)i, k = h_fract(s->t * 0.24f + n * 0.2f);
        const float x = (i % 2 ? -1 : 1) * (0.330f + 0.055f * h_fract(n * 0.38f));
        const float size = (0.064f + 0.026f * h_fract(n * 0.61f)) * h_smooth(0, 0.2f, k);
        const home_spot_t o = home_spot(x + 0.018f * sinf(s->t * 1.7f + n * 2), -0.10f + 0.42f * k,
                                        0.25f * sinf(s->t + n * 3), 1);
        home_shape(s->p, H_PINK, s->k * comes(k, 0.12f, 0.75f), HALO);
        home_heart(s->p, &o, size, 0.6f);
    }
}

static void zzz(const sign_t *s) {
    for (int i = 0; i < 3; i++) {
        const float k = h_fract(s->t * 0.20f + (float)i / 3), z = 0.042f + 0.046f * k;
        const home_spot_t o = home_spot(0.215f + 0.215f * k + 0.012f * sinf(k * 9), 0.165f + 0.350f * k, -0.12f, z);
        home_shape(s->p, H_BLUE, s->k * comes(k, 0.14f, 0.82f), HALO);
        home_line(s->p, &o, -0.5f, 0.5f, 0.5f, 0.5f, 0.17f, 0.17f);
        home_line(s->p, &o, 0.5f, 0.5f, -0.5f, -0.5f, 0.17f, 0.17f);
        home_line(s->p, &o, -0.5f, -0.5f, 0.5f, -0.5f, 0.17f, 0.17f);
    }
}

static void question(const sign_t *s) {
    home_spot_t o = s->top;
    o.y -= 0.008f * sinf(s->t * 2.2f);
    home_shape(s->p, H_BLUE, s->k, HALO);
    home_arc(s->p, &o, 0, 0.040f, 0.040f, 0.0125f, 0.785f, 2.356f);
    home_line(s->p, &o, 0, 0, 0, -0.022f, 0.0125f, 0.0125f);
    home_dot(s->p, &o, 0, -0.064f, 0.0155f);
}

static void bang(const sign_t *s, const home_spot_t *o, float x) {
    home_line(s->p, o, x, -0.022f, x, 0.058f, 0.0095f, 0.0190f);
    home_dot(s->p, o, x, -0.064f, 0.0150f);
}
static void exclaim(const sign_t *s) {
    home_spot_t o = s->top;
    o.k *= 1.12f;
    o.y -= 0.005f * sinf(s->t * 9);
    home_shape(s->p, H_WHITE, s->k, HALO);
    bang(s, &o, 0);
}
static void exclaims(const sign_t *s) {
    home_shape(s->p, H_WHITE, s->k, HALO);
    bang(s, &s->top, -0.030f);
    home_spot_t o = home_spot(s->top.x + s->top.k * 0.034f, s->top.y + s->top.k * 0.008f, -0.24f, s->top.k);
    bang(s, &o, 0);
}

// The mark of anger: four corners that turn away from each other.
static void corners(const sign_t *s, home_rgb_t c, float size, float turn) {
    const home_spot_t o = home_spot(s->top.x, s->top.y, turn, s->top.k * size);
    home_shape(s->p, c, s->k, HALO);
    for (int i = 0; i < 4; i++) {
        const float x = i & 1 ? 0.058f : -0.058f, y = i & 2 ? 0.058f : -0.058f;
        home_arc(s->p, &o, x, y, 0.040f, 0.0085f, atan2f(-y, -x), 0.785f);
    }
}
static void anger(const sign_t *s) {
    corners(s, (home_rgb_t){ 1, 0.16f, 0.22f }, 1.25f / (1 + 0.10f * sinf(s->t * 8)), -0.14f);
}
static void grump(const sign_t *s) {
    corners(s, (home_rgb_t){ 0.72f, 0.86f, 1 }, 1.1f / (1 + 0.05f * sinf(s->t * 3)), 0.11f);
}

static void confetti(const sign_t *s, bool behind) {
    static const home_rgb_t C[] = { { 1, 0.45f, 0.85f }, { 1, 0.80f, 0.30f }, { 0.35f, 0.92f, 1 }, { 0.66f, 0.48f, 1 } };
    for (int i = 0; i < 18; i++) {   // fewer than the design's thirty
        const float n = (float)i, h = h_fract(n * 0.618f), g = h_fract(n * 0.377f);
        if ((h < 0.7f) != behind) continue;
        const float k = h_fract(s->t * (0.30f + 0.16f * g) + h);
        const float x = (h_fract(n * 0.7549f + 0.13f * (float)(i / 7)) - 0.5f) * 1.14f + 0.03f * sinf(s->t * 2 + n);
        const home_spot_t o = home_spot(x, 0.52f - 0.95f * k, s->t * (1.5f + 2 * g) * (g > 0.5f ? 1 : -1) + n, 1);
        const home_at_t a = home_spot_px(s->p, &o, 0, 0);
        home_shape(s->p, C[i % 4], s->k * comes(k, 0.06f, 0.85f), 0);
        STROKE(s->p, ST_BOX, a.x, a.y, 0.0215f * a.m, (0.0095f * fabsf(cosf(s->t * 4 + n)) + 0.0025f) * a.m, o.c, -o.s, 0);
    }
}

static void sweat(const sign_t *s) {
    const float k = h_fract(s->t * 0.42f);
    const home_spot_t o = home_spot(0.300f, 0.185f - 0.10f * k * k, 0.18f, 1.95f);
    home_shape(s->p, (home_rgb_t){ 0.45f, 0.82f, 1 }, s->k * comes(k, 0.15f, 0.8f), HALO);
    home_line(s->p, &o, 0, 0, 0, 0.060f, 0.0235f, 0.002f);
}

static void notes(const sign_t *s) {
    for (int i = 0; i < 3; i++) {
        const float n = (float)i, k = h_fract(s->t * 0.30f + n / 3), side = i == 1 ? -1 : 1;
        const home_spot_t o = home_spot(side * (0.30f + 0.11f * k) + 0.02f * sinf(k * 11), 0.05f + 0.34f * k,
                                        0.25f * sinf(s->t * 2 + n), 1.25f);
        const home_at_t a = home_spot_px(s->p, &o, -0.012f, -0.030f);
        const float c = cosf(0.4f), d = sinf(0.4f);
        home_shape(s->p, i == 1 ? (home_rgb_t){ 0.70f, 0.60f, 1 } : H_BLUE, s->k * comes(k, 0.14f, 0.78f), HALO);
        STROKE(s->p, ST_ELLIPSE, a.x, a.y, 0.0205f * a.m, 0.0150f * a.m, o.c * c - o.s * d, -(o.s * c + o.c * d));
        home_line(s->p, &o, 0.006f, -0.028f, 0.006f, 0.044f, 0.0050f, 0.0050f);
        home_line(s->p, &o, 0.006f, 0.044f, 0.034f, 0.022f, 0.0068f, 0.0068f);
    }
}

// The star of a hope: it shines, and when the hope is gone it falls and goes out.
static void star(const sign_t *s) {
    const float k = s->f->fall, a = s->k * h_smooth(1, 0.86f, k);
    const float x = 0.360f + 0.030f * k, y = 0.262f - 0.80f * k * k, shine = a * h_smooth(0.12f, 0, k);
    if (shine > 0.01f) {
        const home_spot_t o = home_spot(x, y, 0, 1);
        home_shape(s->p, (home_rgb_t){ 1, 0.86f, 0.45f }, shine, HALO);
        for (int i = 0; i < 8; i++) {
            const float w = (float)i * 0.7854f + s->t * 0.25f, far = 0.122f + 0.012f * sinf(s->t * 5 + (float)i * 2);
            home_line(s->p, &o, cosf(w) * 0.098f, sinf(w) * 0.098f, cosf(w) * far, sinf(w) * far, 0.0055f, 0.0055f);
        }
    }
    const home_spot_t o = home_spot(x, y, k * 2.6f + 0.12f * sinf(s->t * 1.6f), 1);
    home_shape(s->p, h_blend((home_rgb_t){ 1, 0.80f, 0.30f }, (home_rgb_t){ 0.30f, 0.40f, 0.62f }, h_smooth(0, 0.35f, k)), a, HALO);
    home_star(s->p, &o, 0.078f * s->pop, 0.006f);
}

static void swirl(const sign_t *s) {
    const home_spot_t o = home_spot(0.345f, 0.190f, 0, 1.15f);
    const home_at_t a = home_spot_px(s->p, &o, 0, 0);
    home_shape(s->p, H_BLUE, s->k, HALO);
    STROKE(s->p, ST_SWIRL, a.x, a.y, 0.062f * a.m, fmodf(s->t * 2.4f, 6.2832f), 0.0215f * a.m, 0.0050f * a.m);
}

static void puff(const sign_t *s) {
    const home_spot_t o = home_spot(0, 0, 0, 1);
    for (int i = 0; i < 3; i++) {
        const float n = (float)i, k = h_fract(s->t * 0.55f + n / 3);
        const home_at_t a = home_spot_px(s->p, &o, -0.16f - 0.30f * k, -0.135f - 0.030f * k + 0.02f * n);
        home_shape(s->p, H_BLUE, s->k * 0.9f * comes(k, 0.2f, 0.5f), HALO);
        STROKE(s->p, ST_RING, a.x, a.y, (0.018f + 0.034f * k) * a.m, 0.0045f * a.m);
    }
}

static void ear(const sign_t *s) {   // the waves go in, towards her
    const home_spot_t o = home_spot(0.372f, 0.035f, 0, 1);
    for (int i = 0; i < 3; i++) {
        const float k = h_fract(-s->t * 0.55f + (float)i / 3);
        home_shape(s->p, H_WHITE, s->k * comes(k, 0.25f, 0.75f), HALO);
        home_arc(s->p, &o, 0, 0, 0.055f + 0.110f * k, 0.0085f, 0.25f, 0.62f);
    }
}

static void sparkles(const sign_t *s) {
    static const float AT[][3] = { { -0.375f, 0.150f, 0.085f }, { 0.375f, 0.205f, 0.085f },
                                   { 0.400f, -0.060f, 0.058f }, { -0.340f, -0.110f, 0.058f } };
    for (int i = 0; i < N(AT); i++) {
        const float g = powf(h_max(sinf(s->t * 1.7f + (float)i * 1.9f), 0), 0.7f);
        const home_spot_t o = home_spot(AT[i][0], AT[i][1], 0, 1);
        home_shape(s->p, H_WHITE, s->k * g, HALO);
        glint(s->p, &o, AT[i][2] * h_max(g, 0.05f));
    }
}

static void motes(const sign_t *s, bool behind) {
    for (int i = 0; i < 9; i++) {
        if ((i % 3 != 0) != behind) continue;
        const float n = (float)i, k = h_fract(s->t * 0.17f + n * 0.618f);
        const home_spot_t o = home_spot((h_fract(n * 0.377f + 0.1f) - 0.5f) * 1.02f + 0.025f * sinf(s->t * 1.1f + n * 2),
                                        -0.34f + 0.72f * k, 0, 1);
        home_shape(s->p, (home_rgb_t){ 1, 0.80f, 0.42f }, s->k * comes(k, 0.2f, 0.6f) * (0.80f + 0.20f * sinf(s->t * 3 + n * 1.7f)), HALO);
        home_dot(s->p, &o, 0, 0, 0.0125f + 0.0085f * h_fract(n * 0.73f));
    }
}

static void moon(const sign_t *s) {
    const home_spot_t o = home_spot(0.375f, 0.250f + 0.008f * sinf(s->t * 1.1f), -0.35f, s->pop);
    home_shape(s->p, H_GOLD, s->k, HALO);
    home_dot(s->p, &o, 0, 0, 0.088f);
    const home_at_t a = home_spot_px(s->p, &o, 0.040f, 0.012f);
    STROKE(s->p, ST_NOT, a.x, a.y, 0.074f * a.m);
    static const float AT[][2] = { { 0.300f, 0.385f }, { 0.470f, 0.120f }, { -0.360f, 0.300f } };
    home_shape(s->p, (home_rgb_t){ 1, 0.93f, 0.72f }, s->k, HALO);
    for (int i = 0; i < N(AT); i++) {
        const home_spot_t q = home_spot(AT[i][0], AT[i][1], 0, 1);
        glint(s->p, &q, 0.050f * (0.75f + 0.25f * sinf(s->t * 2 + (float)i * 2)));
    }
}

static void drop(const sign_t *s) {
    const home_spot_t o = home_spot(0, 0, s->tilt, 1);
    const float x = s->f->act_x, y = s->f->act_y, r = (0.020f + 0.012f * s->f->act_s) * (1 + 0.06f * sinf(s->t * 6));
    home_shape(s->p, (home_rgb_t){ 0.55f, 0.92f, 1 }, s->k, 0.4f);
    home_dot(s->p, &o, x, y, r);
    home_shape(s->p, (home_rgb_t){ 1, 1, 1 }, s->k, 0);
    home_dot(s->p, &o, x - 0.3f * r, y + 0.35f * r, r * 0.32f);
}

static void orbit(const sign_t *s, bool behind) {
    for (int i = 0; i < 4; i++) {
        const float a = s->t * 3.4f + (float)i * 1.5708f, c = cosf(s->tilt), d = sinf(s->tilt);
        if ((sinf(a) > 0) != behind) continue;
        const float x = 0.335f * cosf(a), y = 0.200f + 0.070f * sinf(a), size = 1 - 0.25f * sinf(a);
        const home_spot_t o = home_spot(c * x - d * y, d * x + c * y, s->t * 2 + (float)i + s->tilt, 1);
        home_shape(s->p, i % 2 ? H_BLUE : (home_rgb_t){ 1, 0.82f, 0.35f }, s->k, HALO);
        home_star(s->p, &o, 0.036f * size, 0.004f);
    }
}

static void fly(const sign_t *s) {   // a small light with wings, and a trail
    const float x = s->f->act_x, y = s->f->act_y;
    const home_spot_t o = home_spot(x, y, 0, 1);
    light(s->p, x, y, (home_rgb_t){ 1, 0.66f, 0.20f }, 0.42f * s->k, 170);
    for (int i = 0; i < 4; i++) {
        const float n = (float)i, b = n * 0.05f;
        home_shape(s->p, (home_rgb_t){ 1, 0.82f, 0.40f }, s->k * (0.42f - 0.09f * n), 0);
        home_dot(s->p, &o, 0.030f * sinf(s->t * 5 - b * 24), -0.016f * (n + 1) + 0.012f * cosf(s->t * 6 - b * 30),
                 0.0062f - 0.0010f * n);
    }
    const float w = 0.52f * (0.35f + 0.65f * fabsf(sinf(s->t * 38))) + 0.1f;
    home_shape(s->p, (home_rgb_t){ 0.72f, 0.93f, 1 }, s->k * 0.85f, 0);
    for (int i = 0; i < 2; i++) {
        const float side = i ? 1 : -1, c = cosf(0.65f), d = sinf(0.65f);
        const home_at_t a = home_spot_px(s->p, &o, side * (c * 0.022f - d * 0.004f), d * 0.022f + c * 0.004f);
        STROKE(s->p, ST_ELLIPSE, a.x, a.y, 0.0205f * a.m, 0.0205f * w * a.m, c, -side * d);
    }
    home_shape(s->p, (home_rgb_t){ 1, 0.90f, 0.55f }, s->k, HALO);
    home_dot(s->p, &o, 0, 0, 0.0165f);
}

static void bubble(const sign_t *s) {
    const float size = 0.112f * s->f->act_s + 0.004f, pop = s->f->act_s > 0.8f ? 1 - s->k : 0;
    const home_spot_t o = home_spot(s->f->act_x, s->f->act_y - 0.5f * size, 0, 1);
    const home_at_t a = home_spot_px(s->p, &o, 0, 0);
    const float r = size * (1 + 0.35f * pop) * a.m, w = 1 + 0.035f * sinf(s->t * 6);
    home_shape_t *in = home_shape(s->p, (home_rgb_t){ 0.62f, 0.80f, 1 }, s->k * 0.20f, 0);
    in->bottom = (home_rgb_t){ 0.80f, 0.55f, 1 };
    STROKE(s->p, ST_ELLIPSE, a.x, a.y, r * w, r / w, 1, 0);
    home_shape(s->p, (home_rgb_t){ 0.86f, 0.97f, 1 }, s->k, HALO);
    STROKE(s->p, ST_RING, a.x, a.y, r, 0.0034f * a.m);
    home_shape(s->p, (home_rgb_t){ 1, 1, 1 }, s->k * 0.9f, 0);
    STROKE(s->p, ST_ELLIPSE, a.x - 0.42f * r, a.y - 0.46f * r, 0.20f * r, 0.10f * r, 0.765f, -0.644f);
    if (pop < 0.01f) return;
    home_shape(s->p, H_WHITE, s->k, 0);
    for (int i = 0; i < 8; i++) {
        const float v = (float)i * 0.7854f + 0.3f, near = size + 0.02f + 0.06f * pop, far = size + 0.05f + 0.07f * pop;
        home_line(s->p, &o, cosf(v) * near, sinf(v) * near, cosf(v) * far, sinf(v) * far, 0.0055f, 0.0055f);
    }
}

static void achoo(const sign_t *s) {
    const home_spot_t o = home_spot(0, 0, s->tilt, 1);
    const float k = s->f->act_s;
    home_shape(s->p, H_BLUE, s->k * h_smooth(0.02f, 0.2f, k) * h_smooth(1, 0.80f, k), HALO);
    for (int i = 0; i < 14; i++) {
        const float n = (float)i, a = -1.5708f + (n - 6.5f) * 0.20f, far = 0.08f + (0.16f + 0.26f * h_fract(n * 0.618f + 0.2f)) * k;
        home_dot(s->p, &o, cosf(a) * 1.25f * far, H_LIPS_Y + sinf(a) * 0.75f * far,
                 (0.0085f + 0.0095f * h_fract(n * 0.377f)) * (1 - 0.4f * k));
    }
    home_shape(s->p, H_WHITE, s->k * h_smooth(0.02f, 0.15f, k) * h_smooth(0.95f, 0.55f, k), HALO);
    for (int i = 0; i < 6; i++) {
        const float a = -1.5708f + ((float)i - 2.5f) * 0.46f, x = cosf(a) * 1.25f, y = sinf(a) * 0.75f;
        home_line(s->p, &o, x * (0.10f + 0.16f * k), H_LIPS_Y + y * (0.10f + 0.16f * k),
                  x * (0.14f + 0.26f * k), H_LIPS_Y + y * (0.14f + 0.26f * k), 0.0075f, 0.0075f);
    }
}

static void breath(const sign_t *s) {
    const home_spot_t o = home_spot(0, 0, s->tilt, 1);
    for (int i = 0; i < 3; i++) {
        const float n = (float)i, k = h_clamp(s->f->act_s * 1.35f - n * 0.16f, 0, 1);
        const float x = 0.07f + 0.30f * k, y = H_LIPS_Y - 0.030f - 0.020f * n + 0.055f * k * k;
        const float r = 0.020f + 0.040f * k * (1 - 0.18f * n);
        home_shape(s->p, (home_rgb_t){ 0.70f, 0.90f, 1 }, s->k * 0.80f * comes(k, 0.12f, 0.55f), HALO);
        home_dot(s->p, &o, x, y, r);
        home_dot(s->p, &o, x + 0.9f * r, y - 0.25f * r, 0.72f * r);
        home_dot(s->p, &o, x - 0.9f * r, y - 0.25f * r, 0.70f * r);
    }
}

static void snow(const sign_t *s, bool behind) {
    for (int i = 0; i < 9; i++) {
        if ((i % 4 != 0) != behind) continue;
        const float n = (float)i, h = h_fract(n * 0.618f), k = h_fract(s->t * (0.16f + 0.08f * h) + n * 0.377f);
        const home_spot_t o = home_spot((h_fract(n * 0.7549f) - 0.5f) * 1.10f + 0.030f * sinf(s->t * 1.4f + n * 2),
                                        0.46f - 0.86f * k, s->t * 0.7f + n, 0.024f + 0.012f * h);
        home_shape(s->p, H_WHITE, s->k * comes(k, 0.12f, 0.80f), HALO);
        for (int j = 0; j < 3; j++) {
            const float a = (float)j * 1.0472f, w = 0.0044f / o.k;
            home_line(s->p, &o, -cosf(a), -sinf(a), cosf(a), sinf(a), w, w);
        }
    }
}

static void shoot(const sign_t *s) {   // falling stars, behind her
    const float vx = 0.922f, vy = -0.387f;
    for (int i = 0; i < 3; i++) {
        const float n = (float)i, w = s->t * 0.42f + n * 0.27f, k = h_fract(w), h = h_fract(sinf(floorf(w) * 12.7f + n * 4.1f) * 43.7f);
        const home_spot_t o = home_spot(h_mix(-0.62f, 0.70f, k), h_mix(0.44f + 0.16f * h, -0.02f + 0.20f * h, k), s->t * 2 + n, 1);
        const home_spot_t line = home_spot(o.x, o.y, 0, 1);
        const float a = s->k * comes(k, 0.15f, 0.78f);
        home_shape(s->p, (home_rgb_t){ 0.62f, 0.80f, 0.95f }, a * 0.55f, 0);
        home_line(s->p, &line, -vx * 0.20f, -vy * 0.20f, 0, 0, 0.001f, 0.0085f);
        home_shape(s->p, (home_rgb_t){ 1, 0.90f, 0.58f }, a, HALO);
        home_star(s->p, &o, 0.032f, 0.003f);
    }
    for (int i = 0; i < 5; i++) {
        const float n = (float)i;
        const home_spot_t o = home_spot((h_fract(n * 0.618f) - 0.5f) * 1.15f, 0.10f + 0.42f * h_fract(n * 0.377f + 0.2f), 0, 1);
        home_shape(s->p, H_WHITE, s->k * (0.5f + 0.5f * sinf(s->t * 2.6f + n * 1.9f)), 0);
        glint(s->p, &o, 0.034f);
    }
}

static void bulb(const sign_t *s) {
    const home_spot_t o = home_spot(0.350f, 0.262f, 0, s->pop);
    const float g = 0.85f + 0.15f * sinf(s->t * 9);
    light(s->p, 0.350f, 0.262f, (home_rgb_t){ 1, 0.70f, 0.22f }, 0.38f * s->k * g, 70);
    home_shape(s->p, (home_rgb_t){ 1, 0.86f, 0.42f }, s->k, HALO);
    home_dot(s->p, &o, 0, 0, 0.052f);
    home_line(s->p, &o, 0, -0.034f, 0, -0.056f, 0.030f, 0.021f);
    home_shape(s->p, (home_rgb_t){ 0.53f, 0.78f, 0.85f }, s->k, 0);
    const home_at_t a = home_spot_px(s->p, &o, 0, -0.088f);
    STROKE(s->p, ST_BOX, a.x, a.y, 0.021f * a.m, 0.014f * a.m, 1, 0, 0.005f * a.m);
    home_shape(s->p, (home_rgb_t){ 0.75f, 0.42f, 0.05f }, s->k, 0);
    home_line(s->p, &o, -0.016f, -0.004f, 0, -0.022f, 0.0036f, 0.0036f);
    home_line(s->p, &o, 0.016f, -0.004f, 0, -0.022f, 0.0036f, 0.0036f);
    home_shape(s->p, (home_rgb_t){ 1, 0.90f, 0.55f }, s->k, HALO);
    for (int i = 0; i < 5; i++) {
        const float w = 1.5708f + ((float)i - 2) * 0.70f, far = 0.100f + 0.010f * g;
        home_line(s->p, &o, cosf(w) * 0.076f, sinf(w) * 0.076f, cosf(w) * far, sinf(w) * far, 0.0062f, 0.0062f);
    }
}

static void wink(const sign_t *s) {   // a glint at the eye that shut
    const float c = cosf(s->tilt), d = sinf(s->tilt);
    const float at[2][2] = { { 0.232f, 0.095f }, { 0.302f, 0.157f } };
    for (int i = 0; i < 2; i++) {
        const home_spot_t o = home_spot(c * at[i][0] - d * at[i][1], d * at[i][0] + c * at[i][1], s->tilt + (i ? 0 : 0.25f * s->k), 1);
        home_shape(s->p, i ? H_BLUE : H_WHITE, s->k, HALO);
        glint(s->p, &o, i ? 0.050f * s->k : 0.110f * sinf(3.1416f * h_clamp(s->k * 0.62f, 0, 1)));
    }
}

void home_sign_shapes(home_paint_t *p, bool behind) {
    const home_frame_t *f = &p->f;
    if (!f->sign || f->sign_shown < 0.01f) return;
    const float pop = h_mix(0.6f, 1, f->sign_shown);
    const sign_t s = { p, f, f->time, f->sign_shown, pop, f->tilt, home_spot(0.335f, 0.205f, -0.14f, 1.35f * pop) };
    switch (f->sign) {   // these go round her, or behind her
    case SIGN_CONFETTI: confetti(&s, behind); return;
    case SIGN_MOTES: motes(&s, behind); return;
    case SIGN_ORBIT: orbit(&s, behind); return;
    case SIGN_SNOW: snow(&s, behind); return;
    case SIGN_SHOOT: if (behind) shoot(&s); return;
    default: break;
    }
    if (behind) return;
    static void (*const DRAW[])(const sign_t *) = {
        [SIGN_RAYS] = rays, [SIGN_RAIN] = rain, [SIGN_DOTS] = dots, [SIGN_HEARTS] = hearts, [SIGN_ZZZ] = zzz,
        [SIGN_TICKS] = ticks, [SIGN_QUESTION] = question, [SIGN_EXCLAIM] = exclaim, [SIGN_EXCLAIMS] = exclaims,
        [SIGN_ANGER] = anger, [SIGN_GRUMP] = grump, [SIGN_SWEAT] = sweat, [SIGN_NOTES] = notes,
        [SIGN_STAR] = star, [SIGN_SWIRL] = swirl, [SIGN_PUFF] = puff, [SIGN_EAR] = ear,
        [SIGN_SPARKLES] = sparkles, [SIGN_MOON] = moon, [SIGN_DROP] = drop, [SIGN_FLY] = fly,
        [SIGN_BUBBLE] = bubble, [SIGN_ACHOO] = achoo, [SIGN_BREATH] = breath, [SIGN_BULB] = bulb,
        [SIGN_GLINT] = wink,
    };
    if (f->sign < N(DRAW) && DRAW[f->sign]) DRAW[f->sign](&s);
}

// ─── Her hats ───

// Where the top of her head is, turned with it.
static home_spot_t crown(const home_paint_t *p, float turn, float size) {
    const home_frame_t *f = &p->f;
    const float x = 0.10f * f->look_x, y = f->head_size.y - 0.022f, c = cosf(f->tilt), s = sinf(f->tilt);
    return home_spot(c * x - s * y, s * x + c * y, f->tilt + turn, size);
}

static void party_hat(home_paint_t *p, float k) {
    home_spot_t o = crown(p, 0, 1);
    const home_at_t foot = home_spot_px(p, &o, 0.055f, -0.004f);
    o = (home_spot_t){ (foot.x - p->body.head.x) / p->body.head.m, (p->body.head.y - foot.y) / p->body.head.m, 0, 0, 0 };
    o = home_spot(o.x, o.y, p->f.tilt + 0.20f, h_mix(0.4f, 1, k));
    static const home_rgb_t C[] = { { 1, 0.42f, 0.84f }, { 1, 0.82f, 0.34f }, { 0.36f, 0.90f, 1 } };
    home_shape(p, C[0], k, 0)->flags = SH_KEEP;
    home_line(p, &o, 0, 0.034f, 0, 0.176f, 0.080f, 0.008f);
    // Its foot is cut along her head.
    const home_at_t a = home_spot_px(p, &o, 0, 0.004f);
    STROKE(p, ST_CUT, o.s, o.c, o.s * a.x + o.c * a.y);
    for (int i = 0; i < 4; i++) {
        const float y = 0.030f + 0.040f * (float)i;
        home_shape(p, C[1 + i % 2], k, 0)->flags = SH_CLIP;
        home_line(p, &o, -0.11f, y + 0.050f, 0.11f, y - 0.050f, 0.0085f, 0.0085f);
    }
    home_shape(p, (home_rgb_t){ 1, 0.96f, 0.86f }, k, 0);
    home_line(p, &o, -0.092f, 0.000f, 0.092f, 0.000f, 0.0080f, 0.0080f);
    home_dot(p, &o, 0, 0.190f, 0.028f);
}

static void night_cap(home_paint_t *p, float k) {
    const home_spot_t o = crown(p, 0, h_mix(0.6f, 1, k));
    const float sway = 0.012f * sinf(p->f.time * 1.3f), tip_x = 0.255f + sway, tip_y = 0.010f;
    float last_x = 0, last_y = -0.006f, last_r = 0.118f;
    home_shape_t *s = home_shape(p, (home_rgb_t){ 0.58f, 0.50f, 1 }, k, 0);
    s->bottom = (home_rgb_t){ 0.36f, 0.30f, 0.86f };
    s->flags = SH_KEEP;
    for (int i = 1; i <= 7; i++) {
        const float t = (float)i / 7, u = 1 - t;
        const float x = 2 * u * t * 0.020f + t * t * tip_x, y = -0.006f * u * u + 2 * u * t * 0.180f + t * t * tip_y;
        const float r = h_mix(0.118f, 0.018f, powf(t, 0.62f));
        home_line(p, &o, last_x, last_y, x, y, last_r, r);
        last_x = x;
        last_y = y;
        last_r = r;
    }
    const home_at_t a = home_spot_px(p, &o, 0, -0.004f);
    STROKE(p, ST_CUT, o.s, o.c, o.s * a.x + o.c * a.y);
    home_shape(p, (home_rgb_t){ 0.70f, 0.64f, 1 }, k * 0.7f, 0)->flags = SH_CLIP;
    for (int i = 0; i < 2; i++) home_line(p, &o, 0.02f + 0.075f * (float)i, 0.15f, 0.075f + 0.085f * (float)i, -0.02f, 0.010f, 0.010f);
    home_shape(p, (home_rgb_t){ 0.92f, 0.96f, 1 }, k, 0);
    home_line(p, &o, -0.108f, -0.006f, 0, 0.004f, 0.023f, 0.023f);
    home_line(p, &o, 0, 0.004f, 0.108f, -0.006f, 0.023f, 0.023f);
    home_dot(p, &o, tip_x, tip_y, 0.031f);
}

void home_hat_shapes(home_paint_t *p) {
    if (!p->f.hat || p->f.hat_shown < 0.01f) return;
    if (p->f.hat == HAT_PARTY) party_hat(p, p->f.hat_shown);
    else night_cap(p, p->f.hat_shown);
}

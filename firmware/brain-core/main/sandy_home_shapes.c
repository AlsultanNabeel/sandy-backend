// Small flat shapes: eyes, signs, what she holds. Each is a group of strokes; a row of a shape is
// the nearest stroke's distance at every pixel, then one pass that turns distance into colour with
// a soft edge and a halo.

#include "sandy_home_priv.h"

#define FAR       99.0f
#define FADE_END  5.0f          // soft light (ST_BLOB) ends here
#define HALO_FALL 0.205f        // how fast it falls, a pixel (the design's e^-42d at her size)

static int16_t low(float v) { return (int16_t)h_clamp(floorf(v), -1, HOME_SIDE); }
static int16_t high(float v) { return (int16_t)h_clamp(ceilf(v), -1, HOME_SIDE); }

home_shape_t *home_shape(home_paint_t *p, home_rgb_t colour, float alpha, float halo) {
    static home_shape_t spare;   // with no room left the shape is drawn nowhere
    home_shape_t *s = p->shapes < HOME_SHAPES ? &p->shape[p->shapes++] : &spare;
    *s = (home_shape_t){ .box = { HOME_SIDE, HOME_SIDE, -1, -1 }, .top = colour, .bottom = colour,
                         .alpha = h_clamp(alpha, 0, 1), .first = p->strokes };
    s->halo = (home_rgb_t){ colour.r * halo, colour.g * halo, colour.b * halo };
    return s;
}

// How far from a shape its light is still seen, or its soft edge when it has none.
static float shines_to(const home_shape_t *s) {
    const float most = h_max(s->halo.r, h_max(s->halo.g, s->halo.b)) * s->alpha;
    return most <= 0.01f ? 0.5f : most < 0.3f ? HALO_PX * 0.7f : HALO_PX;
}

// How far a stroke reaches from its middle, or from both its ends.
static bool reach(const home_stroke_t *k, const home_eye_at_t *eyes, float b[4]) {
    const float *v = k->p;
    float r = v[2], t;
    switch (k->kind) {
    case ST_LINE:
        t = h_max(v[4], v[5]);
        b[0] = h_min(v[0], v[2]) - t;
        b[1] = h_min(v[1], v[3]) - t;
        b[2] = h_max(v[0], v[2]) + t;
        b[3] = h_max(v[1], v[3]) + t;
        return true;
    case ST_RING: case ST_ARC: r = v[2] + v[3]; break;
    case ST_ELLIPSE: r = h_max(v[2], v[3]); break;
    case ST_BOX: r = h_long(v[2], v[3]); break;
    case ST_HEART: r = v[2] * 1.15f; break;
    case ST_STAR: r = v[2] + v[5]; break;
    case ST_SWIRL: r = v[2]; break;
    case ST_EYE: {
        const home_eye_at_t *e = &eyes[(int)v[0]];
        b[0] = e->x - e->wide;
        b[1] = e->y - e->high;
        b[2] = e->x + e->wide;
        b[3] = e->y + e->high;
        return true;
    }
    case ST_WAVY:
        b[0] = 0;
        b[1] = v[0] - v[1] - v[4];
        b[2] = HOME_SIDE - 1;
        b[3] = v[0] + v[1] + v[4];
        return true;
    case ST_BLOB:   // light: out to where 1/150 of it is left
        b[0] = v[0] - 2.24f / h_root(v[2]);
        b[1] = v[1] - 2.24f / h_root(v[3]);
        b[2] = v[0] + 2.24f / h_root(v[2]);
        b[3] = v[1] + 2.24f / h_root(v[3]);
        return true;
    case ST_CUT: case ST_NOT: case ST_WAVE: return false;   // these only take away
    default: break;
    }
    b[0] = v[0] - r;
    b[1] = v[1] - r;
    b[2] = v[0] + r;
    b[3] = v[1] + r;
    return true;
}

void home_stroke(home_paint_t *p, home_stroke_kind_t kind, const float *v, int n) {
    if (p->strokes >= HOME_STROKES || !p->shapes) return;
    home_shape_t *s = &p->shape[p->shapes - 1];
    home_stroke_t *k = &p->stroke[p->strokes++];
    *k = (home_stroke_t){ .kind = (uint8_t)kind, .box = { 0, 0, HOME_SIDE - 1, HOME_SIDE - 1 } };
    memcpy(k->p, v, (size_t)n * sizeof(float));
    s->count = (uint8_t)(p->strokes - s->first);
    float b[4];
    if (!reach(k, p->eye, b)) return;
    const float more = shines_to(s) + 0.5f;
    k->box = (home_rect_t){ low(b[0] - more), low(b[1] - more), high(b[2] + more), high(b[3] + more) };
    if (k->box.x1 < s->box.x1) s->box.x1 = k->box.x1;
    if (k->box.y1 < s->box.y1) s->box.y1 = k->box.y1;
    if (k->box.x2 > s->box.x2) s->box.x2 = k->box.x2;
    if (k->box.y2 > s->box.y2) s->box.y2 = k->box.y2;
}

// What is clipped to a shape is drawn no wider than it.
void home_layer_done(home_paint_t *p, home_layer_t layer) {
    const home_body_t *b = &p->body;
    home_rect_t in = { low(b->bound_left), low(b->bound_top), high(b->bound_right), high(b->bound_bottom) };
    for (int i = layer ? p->layer_end[layer - 1] : 0; i < p->shapes; i++) {
        home_shape_t *s = &p->shape[i];
        if (s->flags & SH_CLIP) {
            if (s->box.x1 < in.x1) s->box.x1 = in.x1;
            if (s->box.y1 < in.y1) s->box.y1 = in.y1;
            if (s->box.x2 > in.x2) s->box.x2 = in.x2;
            if (s->box.y2 > in.y2) s->box.y2 = in.y2;
        }
        if (s->flags & SH_KEEP) in = s->box;
    }
    p->layer_end[layer] = p->shapes;
}

// ─── Distances, in pixels ───

static float to_ellipse(float x, float y, float rx, float ry) {
    const float ux = x / rx, uy = y / ry, k = h_root(ux * ux + uy * uy);
    if (k < 0.001f) return -h_min(rx, ry);
    const float vx = ux / rx, vy = uy / ry;
    return k * (k - 1) / h_root(vx * vx + vy * vy);
}

static float to_box(float x, float y, float hw, float hh, float round) {
    const float ax = fabsf(x) - hw + round, ay = fabsf(y) - hh + round;
    const float ox = h_max(ax, 0), oy = h_max(ay, 0);
    return h_root(ox * ox + oy * oy) + h_min(h_max(ax, ay), 0) - round;
}

// A heart one unit high, its point at the origin, y up.
static float to_heart(float x, float y) {
    x = fabsf(x);
    if (y + x > 1) return h_long(x - 0.25f, y - 0.75f) - 0.35355f;
    const float m = 0.5f * h_max(x + y, 0), a = x * x + (y - 1) * (y - 1);
    const float b = (x - m) * (x - m) + (y - m) * (y - m);
    const float d = h_root(h_min(a, b));
    return x > y ? d : -d;
}

static float to_star(float x, float y, float r) {
    x = fabsf(x);
    float d = 2 * h_max(0.809017f * x - 0.587785f * y, 0);
    x -= d * 0.809017f;
    y += d * 0.587785f;
    d = 2 * h_max(-0.809017f * x - 0.587785f * y, 0);
    x += d * 0.809017f;
    y += d * 0.587785f;
    x = fabsf(x);
    y -= r;
    const float ex = 0.45f * 0.587785f, ey = 0.45f * 0.809017f - 1;
    const float h = h_clamp((x * ex + y * ey) / (ex * ex + ey * ey), 0, r);
    d = h_long(x - ex * h, y - ey * h);
    return y * ex - x * ey > 0 ? d : -d;
}

static float to_arc(const float *v, float x, float y) {
    const float l = h_root(x * x + y * y);
    if (x * v[4] + y * v[5] >= l * v[6]) return fabsf(l - v[2]) - v[3];
    // Past the ends: from the nearer one, a round end.
    const float s = h_root(h_max(1 - v[6] * v[6], 0)), side = v[4] * y - v[5] * x > 0 ? 1 : -1;
    const float ex = v[2] * (v[4] * v[6] - side * v[5] * s), ey = v[2] * (v[5] * v[6] + side * v[4] * s);
    return h_long(x - ex, y - ey) - v[3];
}

static float stroke_at(const home_stroke_t *k, const home_eye_at_t *eyes, float px, float py) {
    const float *v = k->p;
    const float x = px - v[0], y = py - v[1];
    switch (k->kind) {
    case ST_DOT: return h_root(x * x + y * y) - v[2];
    case ST_RING: return fabsf(h_root(x * x + y * y) - v[2]) - v[3];
    case ST_ARC: return to_arc(v, x, y);
    case ST_ELLIPSE: return to_ellipse(v[4] * x + v[5] * y, v[4] * y - v[5] * x, v[2], v[3]);
    case ST_BOX: return to_box(v[4] * x + v[5] * y, v[4] * y - v[5] * x, v[2], v[3], v[6]);
    case ST_HEART: return to_heart((v[3] * x + v[4] * y) / v[2], -(v[3] * y - v[4] * x) / v[2]) * v[2];
    case ST_STAR: return to_star(v[3] * x + v[4] * y, -(v[3] * y - v[4] * x), v[2]) - v[5];
    case ST_GLINT: {
        const float a = fabsf(v[3] * x + v[4] * y) / v[2], b = fabsf(v[3] * y - v[4] * x) / v[2];
        return h_max((h_root(a) + h_root(b) - 1) * v[2] * 0.45f, (h_root(a * a + b * b) - 1) * v[2] * 0.8f);
    }
    case ST_SWIRL: {
        const float r = h_root(x * x + y * y), g = r / v[4] - (atan2f(-y, x) + v[3]) / 6.2832f;
        return h_max((0.5f - fabsf(h_fract(g) - 0.5f)) * v[4] - v[5], r - v[2]);
    }
    case ST_WAVY: return fabsf(py - v[0] - v[1] * h_wave(px * v[2] + v[3])) - v[4];
    case ST_EYE: return home_eye_distance(&eyes[(int)v[0]], px, py);
    case ST_BLOB: return x * x * v[2] + y * y * v[3];
    default: return FAR;
    }
}

// How much farther a stroke is with every pixel, at the most: the pixels it cannot reach are passed over.
static float quick(uint8_t kind) {
    return kind == ST_GLINT || kind == ST_SWIRL || kind == ST_BLOB || kind == ST_WAVY ? 0 : kind == ST_ELLIPSE || kind == ST_EYE ? 0.6f : 0.95f;
}

// A row of a stroke. `end`: farther than this nothing of it shows.
static void stroke_row(const home_stroke_t *k, const home_eye_at_t *eyes, float *dist, int y, int x1, int x2, float end) {
    const float pace = quick(k->kind), *v = k->p, ry = (float)y - v[1];
    const float dx = v[2] - v[0], dy = v[3] - v[1], len = dx * dx + dy * dy, over = len > 1e-6f ? 1 / len : 0;
    float last = 0;
    bool half = false;                          // the pixel before this one was passed over
    for (int x = x1; x <= x2; x++) {
        float d;
        if (k->kind == ST_LINE) {   // the commonest
            const float rx = (float)x - v[0], h = h_clamp((rx * dx + ry * dy) * over, 0, 1);
            const float qx = rx - dx * h, qy = ry - dy * h;
            d = h_root(qx * qx + qy * qy) - h_mix(v[4], v[5], h);
        } else {
            d = stroke_at(k, eyes, (float)x, (float)y);
        }
        if (d < dist[x]) dist[x] = d;
        if (half && (d + last) / 2 < dist[x - 1]) dist[x - 1] = (d + last) / 2;
        half = d > 2.5f && d <= end && x + 2 <= x2;
        last = d;
        if (half) {                             // its light changes slowly: every other pixel will do
            x++;
        } else if (d > end) {
            x += (int)((d - end) * pace);
        } else if (d < -2) {
            // As deep as this it is all the same until its edge.
            for (int n = (int)((-1 - d) * pace); n > 0 && x < x2; n--) {
                x++;
                if (dist[x] > -1) dist[x] = -1;
            }
        }
    }
}

static void take_away(const home_stroke_t *k, float *dist, int y, int x1, int x2) {
    const float *v = k->p;
    if (k->kind == ST_WAVE && (float)y > v[0] + v[1] + 1) return;   // all of this row stays
    if (k->kind == ST_CUT && h_max(v[0] * (float)x1, v[0] * (float)x2) + v[1] * (float)y - v[2] < -1) return;
    for (int x = x1; x <= x2; x++) {
        float d;
        if (k->kind == ST_CUT) d = v[0] * (float)x + v[1] * (float)y - v[2];
        else if (k->kind == ST_NOT) d = v[2] - h_long((float)x - v[0], (float)y - v[1]);
        else d = v[0] + v[1] * h_wave((float)x * v[2] + v[3]) - (float)y;
        if (d > dist[x]) dist[x] = d;
    }
}

// ─── Colour ───

void home_shapes_init(home_paint_t *p) {
    const float end = expf(-HALO_FALL * HALO_PX);
    for (int i = 0; i <= HALO_PX * 16; i++) {
        const float d = (float)i / 16;
        p->fade[i] = (uint8_t)(255 * h_max(h_fade((float)i * FADE_END / (HALO_PX * 16)) - 0.0067f, 0));
        p->halo[i] = (uint8_t)(255 * (expf(-HALO_FALL * d) - end) / (1 - end) * h_min(d + 0.5f, 1));
    }
}

static void add_light(const home_shape_t *s, const uint8_t *fade, const float *dist, home_px_t *px, const uint8_t *clip, home_px_t ink, int x1, int x2) {
    for (int x = x1; x <= x2; x++) {
        const int far = s->flags & SH_CLIP ? clip[x] + 1 : 256;
        if (far == 1 || dist[x] >= FADE_END) continue;
        h_shine(&px[x], ink, fade[(int)(dist[x] * (HALO_PX * 16 / FADE_END))] * far >> 8);
    }
}

static void cover(const home_shape_t *s, const uint8_t *halo_at, const float *dist, home_px_t *px, uint8_t *clip,
                  home_px_t ink, int x1, int x2) {
    const int alpha = (int)(s->alpha * 256 + 0.5f);
    const home_px_t halo = h_px(s->halo, s->alpha);
    const bool clipped = s->flags & SH_CLIP, keeps = s->flags & SH_KEEP;
    const float end = shines_to(s);
    for (int x = x1; x <= x2; x++) {
        if (dist[x] >= end) continue;
        const int d = (int)(dist[x] * 16), in = h_limit(32 - d * 4, 64);
        const int within = clipped ? clip[x] + 1 : 256;
        if (keeps) clip[x] = (uint8_t)(in < 64 ? in * 4 : 255);
        if (in) h_cover(&px[x], ink, (in * alpha * within + 0x8000) >> 16);
        if (d > 0 && end > 1) h_shine(&px[x], halo, halo_at[d] * within >> 8);
    }
}

static void shape_row(home_paint_t *p, const home_shape_t *s, const home_band_t *b, int r) {
    home_px_t *px = p->px[r];
    uint8_t *clip = p->clip[r];
    const int y = b->row * CELL + r, from = b->c1 * CELL, to = b->c2 * CELL + CELL - 1;
    // What is clipped to a shape shows nowhere on the rows that shape is not on.
    if (s->flags & SH_KEEP) memset(clip + from, 0, (size_t)(to - from + 1));
    const int x1 = s->box.x1 > from ? s->box.x1 : from;
    const int x2 = s->box.x2 < to ? s->box.x2 : to;
    if (y < s->box.y1 || y > s->box.y2 || x2 < x1) return;
    // All of it, whatever part is asked for.
    const int left = s->box.x1 > 0 ? s->box.x1 : 0, right = s->box.x2 < HOME_SIDE - 1 ? s->box.x2 : HOME_SIDE - 1;
    const float end = shines_to(s);
    float *dist = p->dist;
    for (int x = left; x <= right; x++) dist[x] = FAR;
    for (int i = s->first; i < s->first + s->count; i++) {
        const home_stroke_t *k = &p->stroke[i];
        if (y < k->box.y1 || y > k->box.y2) continue;
        const int a1 = k->box.x1 > left ? k->box.x1 : left, a2 = k->box.x2 < right ? k->box.x2 : right;
        if (k->kind == ST_CUT || k->kind == ST_NOT || k->kind == ST_WAVE) take_away(k, dist, y, a1, a2);
        else stroke_row(k, p->eye, dist, y, a1, a2, end);
    }
    const float down = s->box.y2 > s->box.y1 ? (float)(y - s->box.y1) / (float)(s->box.y2 - s->box.y1) : 0;
    const home_px_t ink = h_px(h_blend(s->top, s->bottom, down), s->flags & SH_LIGHT ? s->alpha : 1);
    if (s->flags & SH_LIGHT) add_light(s, p->fade, dist, px, clip, ink, x1, x2);
    else cover(s, p->halo, dist, px, clip, ink, x1, x2);
}

void home_shapes_band(home_paint_t *p, home_layer_t layer, const home_band_t *b) {
    for (int i = layer ? p->layer_end[layer - 1] : 0; i < p->layer_end[layer]; i++) {
        const home_shape_t *s = &p->shape[i];
        if (!(s->flags & SH_KEEP) && (s->box.y1 > b->row * CELL + b->r2 || s->box.y2 < b->row * CELL + b->r1)) continue;
        for (int r = b->r1; r <= b->r2; r++) shape_row(p, s, b, r);
    }
}

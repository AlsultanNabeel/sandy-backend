// The picture, four rows at a time: her room, the floor she stands on, then every layer over it.
// What a frame needs is worked out once, in home_paint_frame; the rows only read it.

#include "sandy_home_priv.h"

#define FLOOR_Y     (-0.55f)
#define FLOOR_STEPS 1000.0f        // entries of the floor's tables for a unit² of distance
#define FLOOR_FAR   0.50f          // her light on the floor ends here; the rings of her dance run to
#define DANCE_FAR   0.836f
#define GLOW_REACH  34             // pixels of light around her that are drawn again as she moves

size_t home_paint_size(void) { return sizeof(home_paint_t); }

void home_paint_init(home_paint_t *p, const uint8_t *room) {
    memset(p, 0, sizeof(*p));
    for (int i = 0; i < 256; i++) {
        const uint8_t *c = room + i * 3;
        p->room_ink[i] = (home_px_t){ (uint32_t)c[0] << 16 | c[2], c[1] };
    }
    p->room = room + 256 * 3;
    home_shapes_init(p);
    p->light = -1;
    p->floor_key[0] = -1;
    p->dirty = (home_rect_t){ 0, 0, HOME_SIDE - 1, HOME_SIDE - 1 };
}

static home_rect_t both(home_rect_t a, home_rect_t b) {
    if (a.x2 < a.x1) return b;
    if (b.x2 < b.x1) return a;
    return (home_rect_t){ a.x1 < b.x1 ? a.x1 : b.x1, a.y1 < b.y1 ? a.y1 : b.y1,
                          a.x2 > b.x2 ? a.x2 : b.x2, a.y2 > b.y2 ? a.y2 : b.y2 };
}
static home_rect_t on_screen(float x1, float y1, float x2, float y2) {
    const float top = HOME_SIDE - 1;
    home_rect_t r = { (int16_t)h_clamp(x1, 0, top), (int16_t)h_clamp(y1, 0, top),
                      (int16_t)h_clamp(x2, 0, top), (int16_t)h_clamp(y2, 0, top) };
    if (x2 < 0 || y2 < 0 || x1 > top || y1 > top) r.x2 = -1;
    return r;
}

void home_paint_wall(home_paint_t *p, const home_wall_t *wall) {
    if (wall) p->wall = *wall;
    else p->wall.light = NULL;
    p->wall_light = -1;            // drawn again with the next frame
}

// ─── The floor ───

// A third of a colour in ten bits each: three lines of the floor make a row.
static uint32_t third(home_rgb_t c) {
    return (uint32_t)h_min(c.r * 85 + 0.5f, 133) << 20 | (uint32_t)h_min(c.g * 85 + 0.5f, 133) << 10 |
           (uint32_t)h_min(c.b * 85 + 0.5f, 133);
}

// Colours that go round as she dances.
static home_rgb_t round_colours(float a) {
    return (home_rgb_t){ 0.5f + 0.5f * cosf(6.2832f * a), 0.5f + 0.5f * cosf(6.2832f * (a + 0.33f)),
                         0.5f + 0.5f * cosf(6.2832f * (a + 0.67f)) };
}

// Her shadow, her light and the rings she stands in, by the square of the distance from her feet.
static void floor_tables(home_paint_t *p) {
    const home_frame_t *f = &p->f;
    const float high = f->stand.y - FLOOR_Y, party = f->disco > 0.01f ? f->time : 0;
    const float key[4] = { f->light, high, f->disco, party };
    float off = 0;
    for (int i = 0; i < 4; i++) off += fabsf(key[i] - p->floor_key[i]);
    if (off < 0.004f) return;
    memcpy(p->floor_key, key, sizeof(key));
    const float less = 1 / (1 + h_max(high, 0) * 9), light = less * f->light;
    home_rgb_t ring[2], run[3];
    for (int i = 0; i < 2; i++) {
        const home_rgb_t still = h_blend(H_GLOW, H_LINE, 0.45f);
        ring[i] = f->disco > 0.01f ? h_blend(still, round_colours(party * 0.5f + (float)i * 0.35f), f->disco) : still;
    }
    for (int i = 0; i < 3; i++) run[i] = round_colours(floorf(party + (float)i / 3) * 0.21f + (float)i * 0.33f);
    for (int n = 0; n < FLOOR_N; n++) {
        const float r2 = ((float)n + 0.5f) / FLOOR_STEPS, r = sqrtf(r2);
        home_rgb_t c = h_add((home_rgb_t){0}, H_GLOW, 0.46f * light * h_max(h_fade(r2 * 9) - h_fade(FLOOR_FAR * FLOOR_FAR * 9), 0));
        for (int i = 0; i < 2; i++) {
            const float q = fabsf(r - (i ? 0.325f : 0.225f));
            c = h_add(c, ring[i], (i ? 0.38f : 0.75f) * light * (h_smooth(0.0095f, 0.001f, q) + 0.28f * h_fade(q * 46)));
        }
        for (int i = 0; i < 3 && f->disco > 0.01f; i++) {   // the rings run out in colours
            const float k = h_fract(party + (float)i / 3), q = fabsf(r - 0.20f - 0.62f * k);
            c = h_add(c, run[i], f->disco * 0.80f * (1 - k) * (1 - k) * (h_smooth(0.012f, 0.002f, q) + 0.35f * h_fade(q * 30)));
        }
        p->floor_ink[n] = third(c);
        if (n < SHADOW_N) p->shadow[n] = (uint8_t)(64 * 0.45f * less * h_fade(r2 * 26));
    }
}

typedef struct { float deep2, left, step; bool there; } floor_row_t;

static float floor_far(const home_frame_t *f) { return f->disco > 0.01f ? DANCE_FAR : FLOOR_FAR; }

static floor_row_t floor_at(const home_frame_t *f, float y) {
    // The ray through this row meets the floor there, as far from the eye for the whole row.
    const float up = ((HOME_SIDE / 2 - 0.5f - y) / HOME_SIDE) * (1.06f / 1.20f) - 0.075f - 0.10f;
    if (up > -0.05f) return (floor_row_t){0};
    const float t = (FLOOR_Y - 0.13f) / up, z = 2.1f - 2.1f * t;
    const float deep = (z - f->stand.z) / HOME_SIZE, px = (1.06f / 1.20f / HOME_SIDE) * t / HOME_SIZE;
    return (floor_row_t){ deep * deep, -(HOME_SIDE / 2 - 0.5f) * px - f->stand.x / HOME_SIZE, px, z > -1.94f };
}

// The square of the distance along a row, in 2^20ths of the tables' steps: it grows from pixel to
// pixel by a step that itself grows evenly. A little is added, so rounding never takes it below 0.
typedef struct { int n, step, more; } square_t;
static square_t square(const floor_row_t *f, int x) {
    const float one = FLOOR_STEPS * 0x100000, at = f->left + f->step * (float)x;
    return (square_t){ (int)(at * at * one) + 0x10000, (int)((2 * at + f->step) * f->step * one), (int)(2 * f->step * f->step * one) };
}
// The pixels of a row whose square of the distance is less than `reach`, and that square at the
// first of them: the same whatever part of the row is asked for.
static bool within(const floor_row_t *f, float reach, int *x1, int *x2, square_t *s) {
    if (reach <= 0) return false;
    const float wide = h_root(reach);
    int a = (int)((-wide - f->left) / f->step) + 1;
    const int b = (int)((wide - f->left) / f->step) - 1;
    if (a < 0) a = 0;
    a &= -CELL;
    *s = square(f, a);
    if (b < *x2) *x2 = b;
    if (a < *x1) {
        const int k = *x1 - a;
        s->n += k * s->step + k * (k - 1) / 2 * s->more;
        s->step += k * s->more;
    } else {
        *x1 = a;
    }
    return *x1 <= *x2;
}

static void shadow_row(const home_paint_t *p, home_px_t *px, const floor_row_t *f, int x1, int x2) {
    square_t s;
    if (!within(f, (float)SHADOW_N / FLOOR_STEPS - f->deep2, &x1, &x2, &s)) return;
    s.n += (int)(f->deep2 * FLOOR_STEPS * 0x100000);
    for (int x = x1; x <= x2; x++, s.n += s.step, s.step += s.more) {
        h_cover(&px[x], (home_px_t){ 0, 0 }, p->shadow[s.n >> 20]);
    }
}

static void floor_row(const home_paint_t *p, home_px_t *px, int y, int x1, int x2) {
    // The rings are thinner than a row where they turn: three lines a row, side by side.
    const floor_row_t up = floor_at(&p->f, (float)y - 0.333f), mid = floor_at(&p->f, (float)y);
    const floor_row_t low = floor_at(&p->f, (float)y + 0.333f);
    const float most = h_max(mid.deep2, h_max(up.deep2, low.deep2));
    if (!up.there || !low.there) return;
    shadow_row(p, px, &mid, x1, x2);
    const float far = floor_far(&p->f);
    square_t s;
    if (!within(&mid, far * far - most, &x1, &x2, &s)) return;
    const float one = FLOOR_STEPS * 0x100000;
    const int n0 = (int)(up.deep2 * one), n1 = (int)(mid.deep2 * one) - n0, n2 = (int)(low.deep2 * one) - n0 - n1;
    const uint32_t *ink = p->floor_ink;
    s.n += n0;
    for (int x = x1; x <= x2; x += CELL) {
        const bool hidden = p->has[x / CELL] & HAS_ALL;   // she stands before it
        home_px_t *q = &px[x];
        for (int i = 0; i < CELL; i++, q++, s.n += s.step, s.step += s.more) {
            if (hidden) continue;
            int n = s.n;
            uint32_t c = ink[n >> 20];
            n += n1;
            c += ink[n >> 20];
            n += n2;
            c += ink[n >> 20];
            q->rb += (c >> 20) << 16 | (c & 0x3FF);
            q->g += c >> 10 & 0x3FF;
        }
    }
}

// ─── A frame ───

static void lights_in_the_room(home_paint_t *p) {
    const home_frame_t *f = &p->f;
    if (f->shelf > 0.01f) {   // the light of her glass on the bookshelf
        home_shape(p, (home_rgb_t){ 0.16f, 0.50f, 0.95f }, 0.80f * f->shelf, 0)->flags = SH_LIGHT;
        STROKE(p, ST_BLOB, HOME_SIDE * (0.5f + f->shelf_x), HOME_SIDE * (0.5f - f->shelf_y),
               1.7f / (0.115f * 0.115f * HOME_SIDE * HOME_SIDE), 1.7f / (0.085f * 0.085f * HOME_SIDE * HOME_SIDE));
    }
    if (f->door > 0.01f) {   // a door opens at the edge of the picture, and its light comes in
        const float w = 0.085f * f->door * HOME_SIDE;
        home_shape(p, (home_rgb_t){ 0.30f, 0.52f, 0.70f }, 0.55f * f->door, 0)->flags = SH_LIGHT;
        STROKE(p, ST_BLOB, 0, 100, 1 / (3600 * f->door + 1), 1 / 9000.0f);
        home_shape(p, (home_rgb_t){ 0.45f, 0.78f, 1 }, 0.85f * f->door, 0.5f);
        STROKE(p, ST_BOX, w / 2 - 4, 103, w / 2 + 4, 66, 1, 0, 0);
    }
}

home_rect_t home_paint_frame(home_paint_t *p, const home_frame_t *f) {
    p->f = *f;
    p->shapes = p->strokes = 0;
    p->cell_row[0] = p->cell_row[1] = -1;
    home_body_frame(p);
    home_face_frame(p);
    home_body_colours(p);
    floor_tables(p);

    lights_in_the_room(p);
    home_wall_shapes(p);
    home_layer_done(p, LAYER_WALL);
    home_sign_shapes(p, true);
    home_layer_done(p, LAYER_BEHIND);
    home_face_shapes(p);
    home_layer_done(p, LAYER_FACE);
    home_held_shapes(p);
    home_layer_done(p, LAYER_HELD);
    home_blanket_shapes(p);
    home_hat_shapes(p);
    home_sign_shapes(p, false);
    home_layer_done(p, LAYER_FRONT);

    const home_body_t *b = &p->body;
    home_rect_t now = on_screen(b->bound_left - GLOW_REACH, b->bound_top - GLOW_REACH,
                                b->bound_right + GLOW_REACH, b->bound_bottom + GLOW_REACH);
    if (b->talk > 0.02f) {
        const float far = HOME_VOICE_FAR * b->unit + 2 * CELL;
        now = both(now, on_screen(b->voice_x - far, b->voice_y - far, b->voice_x + far, b->voice_y + far));
    }
    // The rings on the floor: as far as they shine.
    const float wide = floor_far(f);
    const home_at_t near = home_project_room(f->stand.x, FLOOR_Y, f->stand.z + wide * HOME_SIZE);
    const home_at_t far = home_project_room(f->stand.x, FLOOR_Y, f->stand.z - wide * HOME_SIZE);
    now = both(now, on_screen(b->base.x - wide * near.m, far.y, b->base.x + wide * near.m, near.y));
    for (int i = 0; i < p->shapes; i++) {
        const home_rect_t s = p->shape[i].box;
        if (s.x2 >= s.x1) now = both(now, on_screen(s.x1, s.y1, s.x2, s.y2));
    }
    const float wall = p->wall.light ? f->wall : 0;
    if (fabsf(wall - p->wall_light) > 0.01f || (wall == 0 && p->wall_light != 0)) {
        if (p->wall.light) now = both(now, on_screen(p->wall.x, p->wall.y, p->wall.x + p->wall.w, p->wall.y + p->wall.h));
        else now = (home_rect_t){ 0, 0, HOME_SIDE - 1, HOME_SIDE - 1 };
        p->wall_light = wall;
    }
    const home_rect_t redraw = both(now, p->dirty);
    p->dirty = now;
    return redraw;
}

// ─── Four rows ───

static void room_row(const home_paint_t *p, home_px_t *px, int y, const home_band_t *b) {
    const uint8_t *room = p->room + y * HOME_SIDE;
    for (int c = b->c1; c <= b->c2; c++) {
        if (p->has[c] & HAS_ALL) continue;       // she stands before it
        for (int x = c * CELL; x < (c + 1) * CELL; x++) px[x] = p->room_ink[room[x]];
    }
}

static void wall_row(const home_paint_t *p, home_px_t *px, int y, int x1, int x2) {
    const home_wall_t *w = &p->wall;
    if (!w->light || p->wall_light <= 0 || y < w->y || y >= w->y + w->h) return;
    const uint8_t *light = w->light + (y - w->y) * w->w;
    const int k = (int)(p->wall_light * 256);
    const int a = x1 > w->x ? x1 : w->x, b = x2 < w->x + w->w - 1 ? x2 : w->x + w->w - 1;
    for (int x = a; x <= b; x++) {
        const int l = light[x - w->x] * k >> 8;
        if (l) h_shine(&px[x], (home_px_t){ 204 << 16 | 255, 240 }, l);
    }
}

// Five or six bits a colour would show bands in the dark blue: each pixel is nudged by its place.
static inline uint16_t pack(const home_px_t *px, uint32_t nudge, bool swap) {
    uint32_t rb = px->rb + nudge, g = px->g + (nudge >> 17);
    if ((rb | g) & 0xFF00FF00) {
        if (rb >> 24) rb = (rb & 0xFFFF) | 0x00FF0000;
        if (rb & 0xFF00) rb |= 0xFF;
        if (g >> 8) g = 255;
    }
    const uint32_t c = (rb >> 19) << 11 | (g >> 2) << 5 | (rb >> 3 & 31);
    return (uint16_t)(swap ? c << 8 | c >> 8 : c);
}

H_HOT void pack_row(const home_px_t *px, uint16_t *out, int y, int x1, int x2, bool swap) {
    static const uint32_t NUDGE[4][4] = {
        { 0, 0x40004, 0x10001, 0x50005 }, { 0x60006, 0x20002, 0x70007, 0x30003 },
        { 0x10001, 0x50005, 0, 0x40004 }, { 0x70007, 0x30003, 0x60006, 0x20002 },
    };
    const uint32_t *n = NUDGE[y];
    int x = x1;
    for (; x <= x2 && x & 3; x++) *out++ = pack(&px[x], n[x & 3], swap);
    const uint32_t a = n[0], b = n[1], c = n[2], d = n[3];
    for (; x + 3 <= x2; x += 4, out += 4) {
        out[0] = pack(&px[x], a, swap);
        out[1] = pack(&px[x + 1], b, swap);
        out[2] = pack(&px[x + 2], c, swap);
        out[3] = pack(&px[x + 3], d, swap);
    }
    for (; x <= x2; x++) *out++ = pack(&px[x], n[x & 3], swap);
}

void home_paint(home_paint_t *p, home_rect_t area, uint16_t *out, int stride, int swap) {
    home_band_t b = { .c1 = area.x1 / CELL, .c2 = area.x2 / CELL };
    for (int y = area.y1; y <= area.y2; y = (b.row + 1) * CELL) {
        b.row = y / CELL;
        b.r1 = y - b.row * CELL;
        b.r2 = area.y2 - b.row * CELL < CELL - 1 ? area.y2 - b.row * CELL : CELL - 1;
        home_body_cells(p, &b);
        for (int r = b.r1; r <= b.r2; r++) {
            room_row(p, p->px[r], b.row * CELL + r, &b);
            wall_row(p, p->px[r], b.row * CELL + r, area.x1, area.x2);
            floor_row(p, p->px[r], b.row * CELL + r, b.c1 * CELL, area.x2);
        }
        home_shapes_band(p, LAYER_WALL, &b);
        home_body_glow(p, &b);
        home_shapes_band(p, LAYER_BEHIND, &b);
        home_body_band(p, &b);
        home_shapes_band(p, LAYER_FACE, &b);
        home_arms_band(p, &b, false);
        home_shapes_band(p, LAYER_HELD, &b);
        home_arms_band(p, &b, true);
        home_shapes_band(p, LAYER_FRONT, &b);
        for (int r = b.r1; r <= b.r2; r++, out += stride) {
            if (swap) pack_row(p->px[r], out, r, area.x1, area.x2, true);
            else pack_row(p->px[r], out, r, area.x1, area.x2, false);
        }
    }
}

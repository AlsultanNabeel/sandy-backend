// Her head, her body, her two arms and the light around her. Their distances change slowly over
// the picture, so they are worked out at points four pixels apart and filled in between; every
// colour is then read from a table by how far in the pixel lies.

#include "sandy_home_priv.h"

#define EYE_Z     2.1f          // the camera, looking at the room from here
#define EYE_Y     0.13f
#define VIEW_Y    (-0.075f)
#define ZOOM      1.20f
#define PX_ROOM   (HOME_SIDE * ZOOM / 1.06f)   // a unit of the room at z = 0, in pixels

#define BODY_STEPS 4            // colours a pixel of depth
#define Q          16           // the points keep sixteenths; between them 1/256 is kept
#define NV         4096         // a square of how much a point faces you, 0..1
#define GLOW       0.18f        // her light ends this far from her, in her units
#define GLOW_MOST  1.33f
#define NOWHERE    30000
#define GLOW_UNIT  (127 / GLOW_MOST * 64)     // as the points keep it

// ─── From her space to the screen ───

home_at_t home_project_room(float x, float y, float z) {
    const float k = EYE_Z / (EYE_Z - z);
    return (home_at_t){ HOME_SIDE / 2 - 0.5f + x * k * PX_ROOM,
                        HOME_SIDE / 2 - 0.5f - (0.10f + (y - EYE_Y) * k - VIEW_Y) * PX_ROOM,
                        HOME_SIZE * k * PX_ROOM, z / HOME_SIZE };
}

// Her space turned as she stands (rolled about her middle, then facing), as it is seen.
static home_vec_t turned(const home_frame_t *f, home_vec_t p, float about) {
    const float c = cosf(f->roll), s = sinf(f->roll), cf = cosf(f->face), sf = sinf(f->face);
    const float y = p.y - about, x = c * p.x - s * y;
    return (home_vec_t){ cf * x + sf * p.z, s * p.x + c * y + about, cf * p.z - sf * x };
}

home_at_t home_project(const home_frame_t *f, home_vec_t p) {
    const home_vec_t t = turned(f, p, 0.38f);
    return home_project_room(f->stand.x + HOME_SIZE * t.x, f->stand.y + HOME_SIZE * t.y,
                             f->stand.z + HOME_SIZE * t.z);
}

// A direction on her head into her space: on its side, then down, then to the side.
static home_vec_t head_turn(const home_frame_t *f, float x, float y, float z) {
    const float cz = cosf(f->tilt), sz = sinf(f->tilt), cy = cosf(f->look_y), sy = sinf(f->look_y);
    const float cx = cosf(f->look_x), sx = sinf(f->look_x);
    const float x1 = cz * x - sz * y, y1 = sz * x + cz * y;
    const float y2 = cy * y1 - sy * z, z2 = sy * y1 + cy * z;
    return (home_vec_t){ cx * x1 + sx * z2, y2, cx * z2 - sx * x1 };
}

home_vec_t home_head_point(const home_frame_t *f, float x, float y, float z) {
    const home_vec_t d = head_turn(f, x, y, z);
    return (home_vec_t){ f->head.x + d.x, f->head.y + d.y, f->head.z + d.z };
}

// ─── A frame's shapes ───

// The outline of a turned egg is an ellipse: from the matrix of the egg, the part the screen sees.
static void head_outline(home_body_t *b, const home_frame_t *f) {
    const float size[3] = { f->head_size.x, f->head_size.y, f->head_size.z };
    float c[6] = {0};   // xx, xy, yy, xz, yz, zz
    for (int i = 0; i < 3; i++) {
        home_vec_t a = head_turn(f, i == 0, i == 1, i == 2);
        a = turned(f, a, 0);
        const float s = size[i] * size[i];
        c[0] += s * a.x * a.x;
        c[1] += s * a.x * a.y;
        c[2] += s * a.y * a.y;
        c[3] += s * a.x * a.z;
        c[4] += s * a.y * a.z;
        c[5] += s * a.z * a.z;
    }
    const float det = c[0] * c[2] - c[1] * c[1];
    b->ax = c[2] / det;
    b->ay = c[0] / det;
    b->axy = -c[1] / det;
    b->zx = b->ax * c[3] + b->axy * c[4];
    b->zy = b->axy * c[3] + b->ay * c[4];
    b->sigma = sqrtf(h_max(c[5] - b->zx * c[3] - b->zy * c[4], 1e-5f));
    b->over_sigma = 1 / b->sigma;
    b->over_sigma2 = b->over_sigma * b->over_sigma;
}

static void limb(home_limb_t *l, const home_frame_t *f, const home_arm_t *a, float unit) {
    const home_vec_t *p = &a->shoulder, *q = &a->elbow, *e = &a->hand;
    home_at_t last = {0};
    for (int i = 0; i <= ARM_PIECES; i++) {
        const float t = (float)i / ARM_PIECES, u = 1 - t;
        const float wa = u * u, wb = 2 * u * t, wc = t * t;
        const home_at_t at = home_project(f, (home_vec_t){ wa * p->x + wb * q->x + wc * e->x,
                                                           wa * p->y + wb * q->y + wc * e->y,
                                                           wa * p->z + wb * q->z + wc * e->z });
        l->z[i] = at.z;
        l->r[i] = h_mix(0.040f, 0.058f, h_smooth(0.1f, 0.95f, t)) * at.m / unit;
        if (i) {
            home_piece_t *k = &l->piece[i - 1];
            k->x = last.x / unit;
            k->y = last.y / unit;
            k->dx = (at.x - last.x) / unit;
            k->dy = (at.y - last.y) / unit;
            k->over_len = 1 / h_max(k->dx * k->dx + k->dy * k->dy, 1e-9f);
        }
        const float ux = at.x / unit, uy = at.y / unit;
        l->left = i ? h_min(l->left, ux) : ux;
        l->right = i ? h_max(l->right, ux) : ux;
        l->top = i ? h_min(l->top, uy) : uy;
        l->bottom = i ? h_max(l->bottom, uy) : uy;
        last = at;
    }
    // Folded in front of her it stays one piece with her along the upper arm; with the hand at her
    // chin only the forearm shows.
    l->from = h_mix(h_mix(0.10f, 0.34f, a->folded), 0.56f, h_clamp(a->tucked, 0, 1));
    l->own_from = (int)(l->from * ARM_PIECES);
    l->upper_to = (int)((l->from + 0.36f) * ARM_PIECES) + 1;
    l->thumb_r = 0;
    if (a->tucked > 0.01f) {   // the hand at her chin has a thumb
        const float side = p->x < 0 ? -1 : 1;
        const home_at_t t = home_project(f, (home_vec_t){ e->x + side * 0.046f, e->y - 0.026f, e->z + 0.012f });
        l->thumb_x = t.x / unit;
        l->thumb_y = t.y / unit;
        l->thumb_r = 0.030f * h_min(a->tucked, 1);
    }
}

// Light on her from what she does. One at a time: the strongest.
static void shine(home_body_t *b, home_rgb_t c, home_at_t at, float amount, float width) {
    if (amount <= b->tint_amount) return;
    b->tint = c;
    b->tint_x = at.x;
    b->tint_y = at.y;
    b->tint_amount = amount;
    b->tint_fade = width / (at.m * at.m);
}

static void lights(home_body_t *b, const home_frame_t *f) {
    b->tint_amount = 0;
    const home_vec_t held = { f->prop_x, f->prop_y, f->prop_z };
    if (f->prop == PROP_HEART) {
        shine(b, H_PINK, home_project(f, held), 0.55f * f->prop_shown, h_mix(60, 16, f->prop_size));
    } else if (f->prop == PROP_LAPTOP) {
        const home_vec_t screen = { held.x, held.y + 0.12f, held.z - 0.12f };
        shine(b, H_BLUE, home_project(f, screen), 0.30f * f->prop_shown, 22);
    } else if (f->prop == PROP_LANTERN) {
        shine(b, (home_rgb_t){ 1, 0.75f, 0.42f }, home_project(f, held), 0.55f * f->prop_shown, 26);
    }
    if (f->warm > 0.01f) {
        const home_vec_t hands = { (f->arm[0].hand.x + f->arm[1].hand.x) / 2, f->arm[0].hand.y + 0.020f,
                                   f->arm[0].hand.z };
        shine(b, (home_rgb_t){ 1, 0.80f, 0.46f }, home_project(f, hands), 0.80f * f->warm, 60);
    }
}

static void bound(home_body_t *b, float x, float y, float r) {
    b->bound_left = h_min(b->bound_left, x - r);
    b->bound_right = h_max(b->bound_right, x + r);
    b->bound_top = h_min(b->bound_top, y - r);
    b->bound_bottom = h_max(b->bound_bottom, y + r);
}

void home_body_frame(home_paint_t *p) {
    const home_frame_t *f = &p->f;
    home_body_t *b = &p->body;
    b->base = home_project(f, f->base);
    b->neck = home_project(f, f->neck);
    b->head = home_project(f, f->head);
    const float u = b->unit = b->head.m;
    b->dx = (b->neck.x - b->base.x) / u;
    b->dy = (b->neck.y - b->base.y) / u;
    b->over_len = 1 / h_max(b->dx * b->dx + b->dy * b->dy, 1e-9f);
    b->r_base = 0.158f * f->width * b->base.m / u;
    b->r_neck = 0.074f * f->width * b->neck.m / u;
    b->z_base = b->base.z;
    b->z_neck = b->neck.z;
    head_outline(b, f);
    for (int h = 0; h < 2; h++) limb(&b->arm[h], f, &f->arm[h], u);
    b->held_z = f->prop && f->prop != PROP_BLANKET && f->prop_shown > 0.01f
        ? home_project(f, (home_vec_t){ f->prop_x, f->prop_y, f->prop_z }).z : -9;
    lights(b, f);
    b->glow = f->light;
    const home_at_t lips = home_project(f, home_head_point(f, 0, H_LIPS_Y, 0.20f));
    b->voice_x = lips.x;
    b->voice_y = lips.y;
    b->talk = f->talk;
    // Her lower half is lighter: from 0.36 above the floor she stands on down to it.
    b->low_from = home_project(f, (home_vec_t){ 0, 0.36f, 0 }).y;
    b->low_to = home_project(f, (home_vec_t){ 0, 0, 0 }).y;
    if (b->low_to < b->low_from + 1) b->low_to = b->low_from + 1;   // upside down: no matter

    // Everything of her, for what has to be drawn again.
    const float hx = sqrtf(b->ay / h_max(b->ax * b->ay - b->axy * b->axy, 1e-6f)) * u;
    const float hy = sqrtf(b->ax / h_max(b->ax * b->ay - b->axy * b->axy, 1e-6f)) * u;
    b->bound_left = b->head.x - hx;
    b->bound_right = b->head.x + hx;
    b->bound_top = b->head.y - hy;
    b->bound_bottom = b->head.y + hy;
    bound(b, b->base.x, b->base.y, b->r_base * u);   // over her head as she turns a somersault
    bound(b, b->neck.x, b->neck.y, b->r_neck * u);
    for (int h = 0; h < 2; h++) {
        for (int i = 0; i < ARM_PIECES; i++) {
            const home_piece_t *k = &b->arm[h].piece[i];
            bound(b, (k->x + k->dx) * u, (k->y + k->dy) * u, b->arm[h].r[i + 1] * u);
        }
    }
}

// ─── Colours ───

typedef enum { ON_HEAD, ON_BODY, ON_ARM } part_t;

// The design's glass: dark in the middle, blue towards the edge, a second softer line inside and
// a bright rim. `nv`: how much the point faces you.
static home_rgb_t glass(float nv, part_t part, float low, bool rim) {
    const float rm = 1 - nv, head = part == ON_HEAD, arm = part == ON_ARM;
    home_rgb_t c = h_blend(H_DEEP, H_MID, h_smooth(0.05f, 0.62f, rm) * 0.80f + 0.06f);
    c = h_blend(c, H_MID, (1 - head) * (0.38f + 0.25f * low));
    c = h_blend(c, H_EDGE, low * low * 0.55f * (1 - head));
    c = h_add(c, (home_rgb_t){ 0.03f, 0.15f, 0.10f }, h_smooth(0.52f, 0.44f, nv) * (0.45f + 0.55f * head));
    c = h_add(c, (home_rgb_t){ 0.12f, 0.26f, 0.18f }, h_smooth(0.040f, 0, fabsf(nv - 0.505f)) * head * 0.35f);
    c = h_blend(c, (home_rgb_t){ 0.25f, 0.74f, 1 }, arm * (h_smooth(0.12f, 0.70f, rm) * 0.60f + 0.14f));
    c = h_blend(c, H_EDGE, h_smooth(0.40f, 0.80f, rm) * (0.62f + 0.12f * head));
    if (rim) c = h_blend(c, H_LINE, h_smooth(0.70f - 0.16f * arm, 0.88f - 0.10f * arm, rm) * 0.95f);
    return c;
}

// The light around her falls with the distance, in the room's units.
static float glow_at(float d) {
    const float away = d * HOME_SIZE * 0.95f;
    return 1.02f * h_fade((away + 0.018f) * 30) + 0.25f * h_max(h_fade((away + 0.02f) * 8) - 0.36f, 0);
}

static void glow_table(home_paint_t *p) {
    for (int i = 0; i < 256; i++) {
        const float d = (float)i * (GLOW + 0.02f) / 255 - 0.02f;
        p->glow_fall[i] = (int16_t)(h_max(glow_at(d) - glow_at(GLOW), 0) * GLOW_UNIT);
    }
}

void home_body_colours(home_paint_t *p) {
    if (p->light < 0) glow_table(p);
    if (fabsf(p->f.light - p->light) < 0.004f) return;
    p->light = p->f.light;
    const float k = h_mix(1, p->light, 0.8f);
    const float r = 0.130f * 200 * BODY_STEPS;   // how round her body is: a tube this wide
    for (int low = 0; low < 2; low++) {
        for (int i = 0; i < 128; i++) {
            const float out = h_clamp(1 - (float)i / r, 0, 1);
            p->body_ink[low][i] = h_px(glass(sqrtf(1 - out * out), ON_BODY, (float)low, true), k);
        }
        for (int i = 0; i < 64; i++) {
            p->arm_ink[low][i] = h_px(glass(sqrtf(((float)i + 0.5f) / 64), ON_ARM, (float)low, true), k);
        }
        for (int i = 0; i < 256; i++) {
            p->head_ink[low][i] = h_px(glass(sqrtf(((float)i + 0.5f) / 256), ON_HEAD, 0, !low), k);
        }
    }
    for (int i = 0; i < 128; i++) {
        p->glow_ink[i] = h_px(H_GLOW, h_clamp(p->light, 0, 1.2f) * (float)i * (GLOW_MOST / 127));
    }
}

// ─── The points, four pixels apart ───

static float join(float a, float b, float k) {
    const float h = k - fabsf(a - b), low = h_min(a, b);
    return h > 0 ? low - h * h / (k * 4) : low;
}
// From 0 to 1 as x passes from `a` over 1 / `over`.
static float ramp(float x, float a, float over) {
    x = h_clamp((x - a) * over, 0, 1);
    return x * x * (3 - 2 * x);
}

static int16_t fixed(float v, float unit) { return (int16_t)h_clamp(v * unit, -NOWHERE, NOWHERE); }

// The nearest point of a stretch of an arm: how far (its square), which piece and where on it.
typedef struct { float d, at; int piece; } near_t;

// `upper`: of the stretch that is one piece with her. `own`: of the rest, which passes before her.
static void near_limb(const home_limb_t *l, float x, float y, near_t *upper, near_t *own) {
    *upper = *own = (near_t){ .d = 1e9f };
    for (int i = 0; i < ARM_PIECES; i++) {
        const home_piece_t *k = &l->piece[i];
        const float rx = x - k->x, ry = y - k->y;
        const float h = h_clamp((rx * k->dx + ry * k->dy) * k->over_len, 0, 1);
        const float qx = rx - k->dx * h, qy = ry - k->dy * h, d = qx * qx + qy * qy;
        if (i < l->upper_to && d < upper->d) *upper = (near_t){ d, h, i };
        if (i >= l->own_from && d < own->d) *own = (near_t){ d, h, i };
    }
}
static float along(const near_t *n) { return ((float)n->piece + n->at) * (1.0f / ARM_PIECES); }
static float part_of(const float *v, const near_t *n) { return h_mix(v[n->piece], v[n->piece + 1], n->at); }

static float said(const home_frame_t *f, float seconds) {
    const float x = h_clamp(seconds * 30, 0, HOME_VOICE_SAID - 1.01f);
    const int i = (int)x;
    return h_mix(f->said[i], f->said[i + 1], x - (float)i);
}

// Could this arm be nearer than `d`, or as near as where shapes melt into each other?
static bool could_reach(const home_limb_t *l, float x, float y, float d) {
    const float far = h_min(h_max(d, 0), GLOW) + 0.06f + 0.06f;   // and as thick as it is
    return x > l->left - far && x < l->right + far && y > l->top - far && y < l->bottom + far;
}

// What there is around a point: a shape's edge, only the air around her, or only her.
typedef enum { NEAR_EDGE, IN_AIR, IN_HER } around_t;

static around_t cell(const home_paint_t *p, int column, float yu, float over, int16_t out[FIELDS][COLUMNS]) {
    const home_body_t *b = &p->body;
    const float x = (float)(column * CELL) * over;
    // The body: a tube from her base to her neck, thinner towards the neck.
    const float ax = x - b->base.x * over, ay = yu - b->base.y * over;
    const float h = h_clamp((ax * b->dx + ay * b->dy) * b->over_len, 0, 1);
    const float bx = ax - b->dx * h, by = ay - b->dy * h, off = bx * bx + by * by;
    const float r = h_mix(b->r_base, b->r_neck, ramp(h, 0, 1 / 1.05f)), torso = h_root(off) - r;
    // The head.
    const float hx = x - b->head.x * over, hy = b->head.y * over - yu;
    const float gx = b->ax * hx + b->axy * hy, gy = b->axy * hx + b->ay * hy;
    const float rho2 = gx * hx + gy * hy, w = gx * gx + gy * gy, rho = h_root(rho2);
    const float head = rho < 0.01f ? -0.19f : rho * (rho - 1) * h_over_root(w);
    float nearest = h_min(torso, head);
    const bool near_arm[2] = { could_reach(&b->arm[0], x, yu, nearest), could_reach(&b->arm[1], x, yu, nearest) };
    out[F_ARM_N][column] = out[F_ARM_N + 1][column] = -NV;
    out[F_ARM_V][column] = out[F_ARM_V + 1][column] = 0;
    out[F_ARM_H][column] = out[F_ARM_H + 1][column] = 0;
    out[F_TINT][column] = out[F_GLOW][column] = out[F_HEAD_L][column] = 0;
    if (nearest > GLOW && !near_arm[0] && !near_arm[1] && (b->talk < 0.02f || fabsf(x - b->voice_x * over) > HOME_VOICE_FAR || fabsf(yu - b->voice_y * over) > HOME_VOICE_FAR)) {   // nothing of her
        out[F_BODY][column] = out[F_HEAD][column] = NOWHERE;
        out[F_HEAD_N][column] = -NV;
        return IN_AIR;
    }
    const float left = 1 - rho2, facing = left * b->over_sigma2, inside = h_root(h_max(left, 0));

    // Under her chin her body widens into her head.
    const float beside = h_clamp(nearest * b->unit * 0.6f + 0.5f, 0, 1);   // the point is off her
    float body = join(torso, head + 0.010f, 0.080f);
    for (int a = 0; a < 2; a++) {
        if (!near_arm[a]) continue;
        const home_limb_t *l = &b->arm[a];
        near_t up, n;
        near_limb(l, x, yu, &up, &n);
        const float up_d = h_root(up.d) - part_of(l->r, &up);
        if (along(&n) <= l->from && up.d < n.d) n = up;
        const float thick = part_of(l->r, &n);
        float d = h_root(n.d) - thick, nv = 1 - n.d * h_over(thick * thick);
        // Near the shoulder it grows out of her body; further along it is a shape of its own.
        body = join(body, up_d + 0.25f * ramp(along(&up), l->from + 0.10f, 1 / 0.26f), 0.070f);
        if (l->thumb_r > 0) {
            const float tx = x - l->thumb_x, ty = yu - l->thumb_y, t = tx * tx + ty * ty;
            const float td = h_root(t) - l->thumb_r;
            if (td < d) nv = 1 - t * h_over(l->thumb_r * l->thumb_r);
            d = join(d, td, 0.022f);
        }
        nearest = h_min(nearest, h_min(d, up_d));
        out[F_ARM_N + a][column] = fixed(nv, NV);
        if (nv < -4) continue;   // too far for any of it to show
        const float own = ramp(along(&n), l->from, 1 / 0.22f);
        const float z = part_of(l->z, &n) + h_root(h_max(thick * thick - n.d, 0));
        const float torso_z = torso < 0 ? h_mix(b->z_base, b->z_neck, h) + h_root(h_max(r * r - off, 0)) : -9;
        const float head_z = head < 0 ? b->head.z + b->zx * hx + b->zy * hy + inside * b->sigma : -9;
        const float shows = h_max(ramp(z - h_max(torso_z, head_z), -0.025f, 1 / 0.040f), beside);
        const float v = h_max(own, beside) * shows;
        out[F_ARM_V + a][column] = fixed(v, NV);
        // Over what she holds: only what is nearer than it, her hands.
        out[F_ARM_H + a][column] = fixed(v * ramp(z - b->held_z, -0.045f, 1 / 0.030f), NV);
    }
    out[F_BODY][column] = fixed(body * b->unit, Q);
    out[F_HEAD][column] = fixed(head * b->unit, Q);
    out[F_HEAD_N][column] = fixed(h_clamp(facing * h_over(h_max(w + facing, 0.2f)), -1, 1), NV);
    // The shine on her head: a soft spot up on the left, and along the top.
    if (left > 0) {
        const float nz = inside * b->over_sigma, nx = gx - b->zx * nz, ny = gy - b->zy * nz;
        const float len = h_over_root(nx * nx + ny * ny + nz * nz);
        const float g = h_max((-0.244f * nx + 0.407f * ny + 0.880f * nz) * len, 0), g2 = g * g;
        const float g8 = g2 * g2 * g2 * g2, up = h_max(ny * len, 0);
        out[F_HEAD_L][column] = (int16_t)((0.45f * g8 * g8 * g8 * g2 + 0.24f * up * up * up) * 256 * Q);
    }

    float glow = nearest < GLOW ? p->glow_fall[(int)(h_max(nearest + 0.02f, 0) * (255 / (GLOW + 0.02f)))] : 0;
    float tint = 0;
    const float px = (float)(column * CELL), py = yu * b->unit;
    if (b->talk > 0.02f) {   // each word leaves her as a wave of light, over her and into the room
        const float vx = (px - b->voice_x) * over, vy = (py - b->voice_y) * over, v2 = vx * vx + vy * vy;
        const float v = h_root(v2), wave = said(&p->f, v * (1 / 0.60f));
        glow = h_min(glow + 0.30f * GLOW_UNIT * b->talk * wave * h_max(h_fade(v2 * 14) - 0.03f, 0), 127 * 64);
        tint = 0.26f * wave * h_mix(1, 0.35f, ramp(v, 0.10f, 2));
    }
    if (b->tint_amount > 0) {
        const float tx = px - b->tint_x, ty = py - b->tint_y;
        tint = b->tint_amount * h_fade((tx * tx + ty * ty) * b->tint_fade);
    }
    out[F_GLOW][column] = (int16_t)glow;
    out[F_TINT][column] = fixed(tint, NV);
    if (nearest > 0.05f) return IN_AIR;
    return near_arm[0] || near_arm[1] || (head > -0.05f && (head < 0.05f || torso > -0.05f)) ? NEAR_EDGE : IN_HER;
}

static int16_t (*points(home_paint_t *p, int slot, int row, const home_band_t *b))[COLUMNS] {
    if (p->cell_row[slot] != row || p->cell_from[slot] > b->c1 || p->cell_to[slot] < b->c2) {
        const int first = b->c1 & ~1;   // the same points are worked out whatever part is asked for
        const float over = 1 / p->body.unit;
        const int to = (b->c2 + 2) & ~1;
        const float y = (float)(row * CELL) * over;
        int16_t (*out)[COLUMNS] = p->cells[slot];
        around_t last = cell(p, first, y, over, out);
        for (int c = first + 2; c <= to; c += 2) {
            const around_t now = cell(p, c, y, over, out);
            if (now == last && now != NEAR_EDGE) {   // between two such points nothing turns
                for (int f = 0; f < FIELDS; f++) out[f][c - 1] = (int16_t)((out[f][c - 2] + out[f][c]) >> 1);
            } else {
                cell(p, c - 1, y, over, out);
            }
            last = now;
        }
        p->cell_row[slot] = (int16_t)row;
        p->cell_from[slot] = (int16_t)b->c1;
        p->cell_to[slot] = (int16_t)b->c2;
    }
    return p->cells[slot];
}

static inline int most(const int16_t *a, const int16_t *b) {
    const int k = a[0] > a[1] ? a[0] : a[1], l = b[0] > b[1] ? b[0] : b[1];
    return k > l ? k : l;
}
static inline int least(const int16_t *a, const int16_t *b) {
    const int k = a[0] < a[1] ? a[0] : a[1], l = b[0] < b[1] ? b[0] : b[1];
    return k < l ? k : l;
}

void home_body_cells(home_paint_t *p, const home_band_t *b) {
    if (p->cell_row[!p->upper] == b->row) p->upper = !p->upper;   // the lower row is now the upper
    const int16_t (*u)[COLUMNS] = points(p, p->upper, b->row, b), (*l)[COLUMNS] = points(p, !p->upper, b->row + 1, b);
    for (int c = b->c1; c <= b->c2; c++) {
        const int body = least(&u[F_BODY][c], &l[F_BODY][c]), head = least(&u[F_HEAD][c], &l[F_HEAD][c]);
        if (most(&u[F_GLOW][c], &l[F_GLOW][c]) < 64 && head > NOWHERE / 2) {
            p->has[c] = 0;
            continue;
        }
        int has = HAS_GLOW;
        if (body < Q || head < Q) {
            const int all_body = most(&u[F_BODY][c], &l[F_BODY][c]), all_head = most(&u[F_HEAD][c], &l[F_HEAD][c]);
            if (all_head < -Q) has = HAS_HEAD | HAS_ALL;
            else has |= (head < Q ? HAS_HEAD | HAS_EDGE : 0) | (body < Q ? HAS_BODY : 0) | (all_body < -Q ? HAS_ALL : 0);
        }
        for (int a = 0; a < 2; a++) {
            if (most(&u[F_ARM_N + a][c], &l[F_ARM_N + a][c]) > -NV / 4 &&
                most(&u[F_ARM_V + a][c], &l[F_ARM_V + a][c]) > NV / 128) has |= HAS_ARM << a;
        }
        if (most(&u[F_TINT][c], &l[F_TINT][c]) > NV / 64) has |= HAS_TINT;
        p->has[c] = (uint8_t)has;
    }
}

// ─── Four rows of her ───

// A field over a square: its value at the start of a row of pixels, its step to the right and down.
typedef struct { int v, x, y, xy; } field_t;
static inline field_t field(const home_paint_t *p, int f, int c, int r1) {
    const int16_t *u = &p->cells[p->upper][f][c], *l = &p->cells[!p->upper][f][c];
    const int a = u[0], b = u[1], d = l[0], e = l[1];
    const field_t o = { a * 16, (b - a) * 4, (d - a) * 4, a - b - d + e };
    return (field_t){ o.v + o.y * r1, o.x + o.xy * r1, o.y, o.xy };
}
static inline void down(field_t *f) {
    f->v += f->y;
    f->x += f->xy;
}
// How much of a pixel something covers, 0..64, from its distance.
static inline int covers(int d) { return h_limit(32 - (d >> 2), 64); }

void home_body_glow(home_paint_t *p, const home_band_t *b) {
    for (int c = b->c1; c <= b->c2; c++) {
        if ((p->has[c] & (HAS_GLOW | HAS_ALL)) != HAS_GLOW) continue;
        field_t g = field(p, F_GLOW, c, b->r1);
        for (int r = b->r1; r <= b->r2; r++, down(&g)) {
            home_px_t *q = &p->px[r][c * CELL];
            int v = g.v;
            for (int i = 0; i < CELL; i++, v += g.x, q++) {
                const home_px_t *ink = &p->glow_ink[v >> 10];
                q->rb += ink->rb;
                q->g += ink->g;
            }
        }
    }
}

static int lowness(const home_body_t *b, int y) {
    return (int)(54 * h_smooth(b->low_from, b->low_to, (float)y));
}

typedef struct { int r1, r2, low[CELL]; home_px_t tint; } look_t;

H_HOT void body_square(home_paint_t *p, const look_t *k, int c, bool edge, bool tinted) {
    field_t d = field(p, F_BODY, c, k->r1), t = { 0 };
    if (tinted) t = field(p, F_TINT, c, k->r1);
    for (int r = k->r1; r <= k->r2; r++, down(&d), down(&t)) {
        home_px_t *q = &p->px[r][c * CELL];
        const int low = k->low[r];
        int v = d.v, w = t.v;
        for (int i = 0; i < CELL; i++, q++, v += d.x, w += t.x) {
            const int a = edge ? covers(v) : 64;
            if (edge && !a) continue;
            const int n = h_limit(-v >> 6, 127);
            home_px_t ink = p->body_ink[0][n];
            if (low) h_cover(&ink, p->body_ink[1][n], low);
            if (tinted) h_cover(&ink, k->tint, w >> 10);
            if (edge) h_cover(q, ink, a);
            else *q = ink;
        }
    }
}

H_HOT void head_square(home_paint_t *p, const look_t *k, int c, bool edge, bool tinted) {
    const home_px_t shine = h_px((home_rgb_t){ 0.302f, 0.392f, 0.329f }, 1);
    field_t d = { 0 }, n = field(p, F_HEAD_N, c, k->r1), s = field(p, F_HEAD_L, c, k->r1), t = { 0 };
    field_t b = field(p, F_BODY, c, k->r1);
    if (edge) d = field(p, F_HEAD, c, k->r1);
    if (tinted) t = field(p, F_TINT, c, k->r1);
    for (int r = k->r1; r <= k->r2; r++, down(&d), down(&n), down(&s), down(&t), down(&b)) {
        home_px_t *q = &p->px[r][c * CELL];
        uint8_t *clip = &p->clip[r][c * CELL];
        int v = d.v, nv = n.v, l = s.v, w = t.v, o = b.v;
        for (int i = 0; i < CELL; i++, q++, v += d.x, nv += n.x, l += s.x, w += t.x, o += b.x) {
            const int a = edge ? covers(v) : 64;
            if (edge && !a) continue;
            clip[i] = (uint8_t)(edge && a < 64 ? a * 4 : 255);
            const int in = h_limit(nv >> 8, 255);
            home_px_t ink = p->head_ink[0][in];
            if (in < 40) h_cover(&ink, p->head_ink[1][in], h_limit(32 - (o * 3 >> 5), 64));   // no rim over her body
            const uint32_t much = (uint32_t)(l >> 8);
            ink.rb += shine.rb * much >> 8 & 0x00FF00FF;
            ink.g += shine.g * much >> 8;
            if (tinted) h_cover(&ink, k->tint, w * 5 >> 13);
            if (edge) h_cover(q, ink, a);
            else *q = ink;
        }
    }
}

static look_t look(const home_paint_t *p, const home_band_t *b) {
    look_t k = { .r1 = b->r1, .r2 = b->r2, .tint = h_px(p->body.tint_amount > 0 ? p->body.tint : H_EDGE, 1) };
    for (int r = b->r1; r <= b->r2; r++) k.low[r] = lowness(&p->body, b->row * CELL + r);
    return k;
}

void home_body_band(home_paint_t *p, const home_band_t *b) {
    const look_t k = look(p, b);
    for (int r = b->r1; r <= b->r2; r++) memset(&p->clip[r][b->c1 * CELL], 0, (size_t)(b->c2 - b->c1 + 1) * CELL);
    for (int c = b->c1; c <= b->c2; c++) {
        const int has = p->has[c];
        const bool tinted = has & HAS_TINT;
        if (has & HAS_BODY) {
            if (has & HAS_ALL) tinted ? body_square(p, &k, c, false, true) : body_square(p, &k, c, false, false);
            else body_square(p, &k, c, true, tinted);
        }
        if (has & HAS_HEAD) {
            if (!(has & HAS_EDGE)) tinted ? head_square(p, &k, c, false, true) : head_square(p, &k, c, false, false);
            else head_square(p, &k, c, true, tinted);
        }
    }
}

void home_arms_band(home_paint_t *p, const home_band_t *b, bool hands) {
    if (hands && p->body.held_z < -8) return;   // nothing is held: they are drawn already
    const look_t k = look(p, b);
    // An arm's own thickness, for its soft edge.
    const int thick = (int)(0.052f * p->body.unit * Q / 2);
    for (int h = 0; h < 2; h++) {
        for (int c = b->c1; c <= b->c2; c++) {
            if (!(p->has[c] & HAS_ARM << h)) continue;
            field_t n = field(p, F_ARM_N + h, c, k.r1), v = field(p, (hands ? F_ARM_H : F_ARM_V) + h, c, k.r1);
            field_t t = field(p, F_TINT, c, k.r1);
            for (int r = k.r1; r <= k.r2; r++, down(&n), down(&v), down(&t)) {
                home_px_t *q = &p->px[r][c * CELL];
                int nv = n.v, shows = v.v, w = t.v;
                for (int i = 0; i < CELL; i++, q++, nv += n.x, shows += v.x, w += t.x) {
                    const int a = h_limit(32 + (nv * thick >> 14), 64) * h_limit(shows >> 10, 64) >> 6;
                    if (!a) continue;
                    const int in = h_limit(nv >> 10, 63);
                    home_px_t ink = p->arm_ink[0][in];
                    if (k.low[r]) h_cover(&ink, p->arm_ink[1][in], k.low[r]);
                    if (w >> 10) h_cover(&ink, k.tint, h_limit(w >> 10, 64));
                    h_cover(q, ink, a);
                }
            }
        }
    }
}

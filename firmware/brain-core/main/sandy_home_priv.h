#pragma once
// What the parts of the painter (sandy_home_*.c) share with each other and with nobody else; the
// rest of the robot uses sandy_home_paint.h and sandy_home_rig.h.
//   _paint   one row after another: the room, the floor, then every layer over it
//   _body    her head, body, arms and glow
//   _shapes  small flat shapes: eyes, signs, what she holds
//   _face    her eyes and the rest of her face     _signs  the signs beside her head, the hats
//   _held    what she holds, and what she draws on the wall

#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "sandy_home_paint.h"

// One of her units is this much of the room's.
#define HOME_SIZE 0.90f

typedef struct { float r, g, b; } home_rgb_t;       // 0..1, may go over 1 before it is drawn
// A pixel as it is painted: red and blue in one word, sixteen bits each, green in the other, so two
// multiplications mix all three. 255 is full; light may pile up to 1023 before the row is packed.
typedef struct { uint32_t rb, g; } home_px_t;
typedef struct { float x, y, m; float z; } home_at_t;   // on the screen: pixels, pixels a unit, towards you (units)

// The loops that run for every pixel: a copy of each for the case it is called for.
#define H_HOT static inline __attribute__((always_inline))

static inline float h_min(float a, float b) { return a < b ? a : b; }
static inline float h_max(float a, float b) { return a > b ? a : b; }
static inline float h_clamp(float x, float a, float b) { return x < a ? a : x > b ? b : x; }
static inline int h_limit(int v, int top) { return v < 0 ? 0 : v > top ? top : v; }
static inline float h_mix(float a, float b, float k) { return a + (b - a) * k; }
static inline float h_smooth(float a, float b, float x) {
    x = h_clamp((x - a) / (b - a), 0, 1);
    return x * x * (3 - 2 * x);
}
static inline float h_fract(float x) {
    x -= (float)(int)x;
    return x < 0 ? x + 1 : x;
}
// 1 / √x within a thousandth. The chip has no quick root, and a frame needs tens of thousands.
static inline float h_over_root(float x) {
    union { float f; int32_t i; } y = { .f = x };
    y.i = 0x5F1FFFF9 - (y.i >> 1);
    return y.f * 0.703952253f * (2.38924456f - x * y.f * y.f);
}
// 1 / x for an x above zero, as close.
static inline float h_over(float x) {
    const float r = h_over_root(x);
    return r * r;
}
static inline float h_root(float x) { return x < 1e-12f ? 0 : x * h_over_root(x); }
static inline float h_long(float x, float y) { return h_root(x * x + y * y); }
// A sine within a thousandth.
static inline float h_wave(float x) {
    x = h_fract(x * 0.159154943f + 0.5f) * 2 - 1;
    const float y = 4 * x * (1 - fabsf(x));
    return y * (0.775f + 0.225f * fabsf(y));
}
// e^-x, close enough for light and much faster.
static inline float h_fade(float x) {
    if (x <= 0) return 1;
    float v = 1 - x * (1.0f / 64);
    if (v <= 0) return 0;
    for (int i = 0; i < 6; i++) v *= v;
    return v;
}
static inline home_rgb_t h_blend(home_rgb_t a, home_rgb_t b, float k) {
    return (home_rgb_t){ h_mix(a.r, b.r, k), h_mix(a.g, b.g, k), h_mix(a.b, b.b, k) };
}
static inline home_rgb_t h_add(home_rgb_t a, home_rgb_t b, float k) {
    return (home_rgb_t){ a.r + b.r * k, a.g + b.g * k, a.b + b.b * k };
}

static inline home_px_t h_px(home_rgb_t c, float k) {
    k *= 255;
    return (home_px_t){ (uint32_t)h_limit((int)(c.r * k + 0.5f), 255) << 16 | (uint32_t)h_limit((int)(c.b * k + 0.5f), 255),
                        (uint32_t)h_limit((int)(c.g * k + 0.5f), 255) };
}
// `c` over `q`; `a`: 0..64.
static inline void h_cover(home_px_t *q, home_px_t c, int a) {
    const uint32_t k = (uint32_t)a, l = 64 - k;
    q->rb = (q->rb * l + c.rb * k + 0x00200020) >> 6 & 0x03FF03FF;
    q->g = (q->g * l + c.g * k + 0x20) >> 6;
}
// The light of `c` added to `q`; `k`: 0..255.
static inline void h_shine(home_px_t *q, home_px_t c, int k) {
    q->rb += c.rb * (uint32_t)k >> 8 & 0x00FF00FF;
    q->g += c.g * (uint32_t)k >> 8;
    if ((q->rb | q->g) & 0x02000200) {   // no more than there is room for
        if (q->rb & 0x0200) q->rb = (q->rb & 0xFFFF0000) | 0x1FF;
        if (q->rb & 0x02000000) q->rb = (q->rb & 0xFFFF) | 0x01FF0000;
        if (q->g & 0x0200) q->g = 0x1FF;
    }
}

// Colours of the design (light-home/src/sandy-draw.js), as shown on a screen.
#define H_DEEP  ((home_rgb_t){ 0.00f, 0.185f, 0.57f })
#define H_MID   ((home_rgb_t){ 0.06f, 0.47f, 0.98f })
#define H_EDGE  ((home_rgb_t){ 0.33f, 0.78f, 1.00f })
#define H_LINE  ((home_rgb_t){ 0.86f, 0.98f, 1.00f })
#define H_GLOW  ((home_rgb_t){ 0.03f, 0.36f, 1.00f })
#define H_PINK  ((home_rgb_t){ 1.00f, 0.42f, 0.88f })
#define H_WHITE ((home_rgb_t){ 0.80f, 0.97f, 1.00f })   // the signs' white
#define H_BLUE  ((home_rgb_t){ 0.62f, 0.92f, 1.00f })
#define H_GOLD  ((home_rgb_t){ 1.00f, 0.86f, 0.48f })

// Where her light comes from as she speaks, from the middle of her head. No mouth is drawn there.
#define H_LIPS_Y (-0.100f)

// ─── Small shapes (sandy_home_shapes.c) ───
// A shape is a group of strokes in one colour: their distances are joined (or cut) first, so
// overlapping strokes make one shape with one edge and one halo.
typedef enum {
    ST_DOT,       // x, y, radius
    ST_LINE,      // x, y, x, y, radius at each end
    ST_RING,      // x, y, radius, half its width
    ST_ARC,       // the same, then the middle of the arc (cos, sin) and the cos of its half
    ST_ELLIPSE,   // x, y, radii, turn (cos, sin)
    ST_BOX,       // x, y, half sizes, turn (cos, sin), round corners
    ST_HEART,     // its point x, y, height, turn
    ST_STAR,      // x, y, radius, turn, round corners
    ST_GLINT,     // x, y, radius, turn
    ST_SWIRL,     // x, y, radius, turn as an angle, step between its rounds, half its width
    ST_WAVE,      // keeps what is under y + amount * sin(x * by + from): y, amount, by, from
    ST_WAVY,      // a line like that: the same, then half its width
    ST_CUT,       // keeps what is on one side: a normal (x, y) and how far
    ST_NOT,       // takes a round piece out: x, y, radius
    ST_EYE,       // one of her eyes: which
    ST_BLOB,      // soft light: x, y, 1 / radius² across and down. Alone in its shape
} home_stroke_kind_t;

typedef struct { float p[7]; home_rect_t box; uint8_t kind; } home_stroke_t;

enum {
    SH_CLIP = 1,    // only on the last shape that kept its place (SH_KEEP), or on her head
    SH_KEEP = 2,    // the next ones may be clipped to this one
    SH_LIGHT = 4,   // adds its light instead of covering
};

typedef struct {
    home_rect_t box;
    home_rgb_t top, bottom;         // its colour, from the top of its box to the bottom
    home_rgb_t halo;                // the light around it, black for none
    float alpha;
    uint8_t first, count, flags;
} home_shape_t;

typedef enum { LAYER_WALL, LAYER_BEHIND, LAYER_FACE, LAYER_HELD, LAYER_FRONT, LAYERS } home_layer_t;

#define HOME_SHAPES  72
#define HOME_STROKES 150

typedef struct {
    float x, y, dx, dy, over_len;            // a piece of a line
} home_piece_t;

#define EYE_ROOF 5               // pieces of half the line her eye becomes as she smiles or sleeps
typedef struct {
    float x, y;                     // its middle on the screen
    float ix, iy, jx, jy;           // from pixels to its own space: x outwards, y up
    float to_px, half, thick;       // back to pixels; the upright pill
    float wide, high;               // how far it reaches, in pixels
    float line, side;               // how much of a line it is, how much squeezed shut
    home_piece_t roof[EYE_ROOF], shut;       // half that line; half the > of an eye squeezed shut
    float lid, slant;               // how far down the lid is (above the eye: up), how it slants
    bool there;                     // turned away with her head it is not
} home_eye_at_t;

// ─── Her body (sandy_home_body.c) ───
#define CELL      4                          // the body's distances are worked out this far apart
#define COLUMNS   (HOME_SIDE / CELL + 1)     // points across; the squares between them are one fewer
#define HOME_VOICE_FAR 0.51f                 // the light of her voice ends here, in her units
enum { F_BODY, F_HEAD, F_HEAD_N, F_HEAD_L, F_GLOW, F_TINT, F_ARM_N, F_ARM_V = F_ARM_N + 2, F_ARM_H = F_ARM_V + 2,
       FIELDS = F_ARM_H + 2 };
// What a square of four by four pixels between the points has of her.
enum { HAS_GLOW = 1, HAS_BODY = 2, HAS_HEAD = 4, HAS_ARM = 8, HAS_TINT = 32, HAS_EDGE = 64, HAS_ALL = 128 };
#define ARM_PIECES 6

typedef struct {
    home_piece_t piece[ARM_PIECES];
    float z[ARM_PIECES + 1], r[ARM_PIECES + 1];
    float from;                              // how far along it is still one piece with her
    int upper_to, own_from;                  // the pieces up to there, and from there on
    float thumb_x, thumb_y, thumb_r;
    float left, right, top, bottom;          // where it is
} home_limb_t;

typedef struct {
    home_at_t base, neck, head;
    float dx, dy, over_len;                  // from base to neck
    float r_base, r_neck, z_base, z_neck, unit;
    float ax, ay, axy;                       // the head's outline: ax·x² + 2·axy·x·y + ay·y² = 1
    float sigma, over_sigma, over_sigma2, zx, zy;   // its depth
    float held_z;                            // how near what she holds is, -9 for nothing
    home_limb_t arm[2];
    float glow, fade_near, fade_far;         // the light around her
    home_rgb_t tint;                         // light on her from what she does
    float tint_x, tint_y, tint_amount, tint_fade;
    float voice_x, voice_y, talk;
    float bound_top, bound_bottom, bound_left, bound_right;
    float low_from, low_to;                  // rows: she is lighter towards the floor
} home_body_t;

#define FLOOR_N  700
#define SHADOW_N 160
#define HALO_PX 16                           // the light around a shape ends here

struct home_paint {
    const uint8_t *room;
    home_px_t room_ink[256];
    home_wall_t wall;
    float wall_light;
    home_frame_t f;
    home_body_t body;
    home_eye_at_t eye[2];
    home_shape_t shape[HOME_SHAPES];
    home_stroke_t stroke[HOME_STROKES];
    uint8_t shapes, strokes, layer_end[LAYERS];
    home_rect_t dirty;                       // what the last frame touched

    // Colours by how far in a point lies; made again as her light changes.
    float light;
    home_px_t body_ink[2][128], arm_ink[2][64], head_ink[2][256], glow_ink[128];
    int16_t glow_fall[256];                  // the light around her by the distance from her
    // The floor by the square of the distance from where she stands; ten bits a colour.
    float floor_key[4];
    uint32_t floor_ink[FLOOR_N + 80];        // some black ones: a row may start a little outside
    uint8_t shadow[SHADOW_N + 40];
    uint8_t halo[HALO_PX * 16 + 1], fade[HALO_PX * 16 + 1];   // light by the distance

    // The two rows of points the four rows under way lie between, and what is in their squares.
    int16_t cells[2][FIELDS][COLUMNS];
    int16_t cell_row[2], cell_from[2], cell_to[2];
    uint8_t upper, has[COLUMNS];
    // Four rows of the picture.
    home_px_t px[CELL][HOME_SIDE];
    uint8_t clip[CELL][HOME_SIDE];
    float dist[HOME_SIDE];
};

// Where a point of hers is on the screen; `head`: from the middle of her head, turned with it.
home_at_t home_project(const home_frame_t *f, home_vec_t p);
home_vec_t home_head_point(const home_frame_t *f, float x, float y, float z);
home_at_t home_project_room(float x, float y, float z);

void home_body_frame(home_paint_t *p);
void home_body_colours(home_paint_t *p);
// These paint rows `r1` to `r2` of the four from `row` * CELL down, the squares `c1` to `c2` of them.
typedef struct { int row, r1, r2, c1, c2; } home_band_t;
void home_body_cells(home_paint_t *p, const home_band_t *b);
void home_body_glow(home_paint_t *p, const home_band_t *b);
void home_body_band(home_paint_t *p, const home_band_t *b);
// `hands`: once more over what she holds, only what is nearer than it.
void home_arms_band(home_paint_t *p, const home_band_t *b, bool hands);

// Starts a shape; the strokes that follow are its own.
home_shape_t *home_shape(home_paint_t *p, home_rgb_t colour, float alpha, float halo);
void home_stroke(home_paint_t *p, home_stroke_kind_t kind, const float *v, int n);
#define STROKE(p, kind, ...) \
    home_stroke(p, kind, (const float[]){ __VA_ARGS__ }, (int)(sizeof((const float[]){ __VA_ARGS__ }) / sizeof(float)))
void home_layer_done(home_paint_t *p, home_layer_t layer);
void home_shapes_band(home_paint_t *p, home_layer_t layer, const home_band_t *b);
void home_shapes_init(home_paint_t *p);

// A place to draw at, in units around the middle of her head: where, turned how, how big.
typedef struct { float x, y, c, s, k; } home_spot_t;
home_spot_t home_spot(float x, float y, float turn, float size);
home_at_t home_spot_px(const home_paint_t *p, const home_spot_t *o, float x, float y);
void home_line(home_paint_t *p, const home_spot_t *o, float ax, float ay, float bx, float by, float ra, float rb);
void home_dot(home_paint_t *p, const home_spot_t *o, float x, float y, float r);
void home_arc(home_paint_t *p, const home_spot_t *o, float x, float y, float r, float w, float middle, float half);
void home_heart(home_paint_t *p, const home_spot_t *o, float size, float round);
void home_star(home_paint_t *p, const home_spot_t *o, float r, float round);

void home_face_frame(home_paint_t *p);
void home_face_shapes(home_paint_t *p);
float home_eye_distance(const home_eye_at_t *e, float x, float y);
void home_sign_shapes(home_paint_t *p, bool behind);
void home_hat_shapes(home_paint_t *p);
void home_held_shapes(home_paint_t *p);
void home_blanket_shapes(home_paint_t *p);
void home_wall_shapes(home_paint_t *p);

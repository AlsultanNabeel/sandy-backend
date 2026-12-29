// How she moves. Every control is a spring towards its target, so she blends from wherever she is
// and no way from one pose to another is written by hand. The same engine as the app's
// SandyRig.swift; tests/test_firmware_home_rig.py runs it over the same table.

#include "sandy_home_rig.h"

#include <math.h>
#include <string.h>

typedef struct { float v; uint8_t key; } home_set_t;
typedef struct { float at; uint16_t first; uint8_t count; } home_beat_t;
typedef struct { float amount, hz, phase; uint8_t key; } home_wave_t;
typedef struct { uint16_t first, count; } home_run_t;
typedef struct { uint16_t first, count; float far; } home_drawing_t;

typedef struct home_act {
    const char *name;
    float hz, len, back;          // len 0: a mood, which goes round its loop
    float loop[2], hold[2], quick[2];
    uint8_t talks;
    home_run_t pose, beats, waves, buzz;
} home_act_t;

#include "sandy_home_tables.inc"

#define STEP     (1.0f / 120)
#define TAU      6.2832f
#define PEN      0.50f            // how fast she draws on the wall
#define GRAVITY  3.8f
// Her clock starts over here, so it stays exact on a robot that is on for weeks. Every wave and her
// blinks (one in 3.3 s) come out whole in it.
#define ROUND    3300.0f

// What a prop she holds keeps in place until it has gone; the last five are the prop's own.
static const uint8_t HOLDING[] = {
    HK_L0, HK_L1, HK_L2, HK_R0, HK_R1, HK_R2, HK_B_L, HK_B_R, HK_D_L, HK_D_R,
    HK_PROP_X, HK_PROP_Y, HK_PROP_Z, HK_PROP_TURN, HK_PROP_S,
};
#define HOLDING_N   (sizeof(HOLDING) / sizeof(HOLDING[0]))
#define HOLDING_OWN 10            // where the prop's own begin

static float clampf(float x, float a, float b) { return x < a ? a : x > b ? b : x; }
static float mixf(float a, float b, float k) { return a + (b - a) * k; }
static float smooth(float a, float b, float x) {
    x = clampf((x - a) / (b - a), 0, 1);
    return x * x * (3 - 2 * x);
}

static void pull(home_spring_t *s, float to, float hz, float damp, float dt) {
    const float w = TAU * hz;
    s->speed += (w * w * (to - s->at) - 2 * damp * w * s->speed) * dt;
    s->at += s->speed * dt;
}

static float wave_at(const home_wave_t *w, float t) { return w->amount * sinf(TAU * w->hz * t + w->phase); }

// ─── What she does ───

static void apply(home_rig_t *r, uint16_t first, uint16_t count) {
    for (uint16_t i = first; i < first + count; i++) r->target[SETS[i].key] = SETS[i].v;
}

// The target: rest, then the act's pose, then every beat so far.
static void aim(home_rig_t *r) {
    memcpy(r->target, REST, sizeof(REST));
    memset(r->target + HOME_CONTROLS, 0, sizeof(r->target) - sizeof(REST));
    apply(r, r->act->pose.first, r->act->pose.count);
    for (int i = 0; i < r->act->beats.count; i++) {
        const home_beat_t *b = &BEATS[r->act->beats.first + i];
        if (b->at <= r->clock) apply(r, b->first, b->count);
    }
}

static int last_beat(const home_act_t *a, float clock) {
    int last = -1;
    for (int i = 0; i < a->beats.count; i++) if (BEATS[a->beats.first + i].at <= clock) last = i;
    return last;
}

static void begin(home_rig_t *r, const home_act_t *act) {
    r->act = act;
    r->clock = 0;
    r->last = -1;
    r->again = 0;
    aim(r);
}

// To a second of the act, its beats up to there taken as played.
static void jump_to(home_rig_t *r, float second) {
    r->clock = second;
    r->last = last_beat(r->act, second);
    aim(r);
}

void home_rig_mood(home_rig_t *r, int mood) {
    r->mood = &MOODS[mood >= 0 && mood < HOME_MOODS ? mood : HOME_MOOD_IDLE];
    begin(r, r->mood);
}

static int repeats(const home_act_t *a, float seconds) {
    if (a->hold[1] <= a->hold[0] || seconds <= a->len) return 0;
    return (int)((seconds - a->len) / (a->hold[1] - a->hold[0]) + 0.499f);   // a half goes down
}

void home_rig_play(home_rig_t *r, int play, float seconds) {
    if (play < 0 || play >= HOME_PLAYS) return;
    if (r->act == r->mood) r->back = r->mood->back >= 0 ? r->mood->back : r->clock;
    begin(r, &PLAYS[play]);
    r->again = repeats(r->act, seconds);
}

void home_rig_rest(home_rig_t *r) {
    if (r->act == r->mood) return;
    r->act = r->mood;
    r->again = 0;
    jump_to(r, r->back);
}

bool home_rig_playing(const home_rig_t *r) { return r->act != r->mood; }

float home_play_seconds(int play, float seconds) {
    if (play < 0 || play >= HOME_PLAYS) return 0;
    const home_act_t *a = &PLAYS[play];
    return a->len + repeats(a, seconds) * (a->hold[1] - a->hold[0]);
}

static int named(const home_act_t *acts, int n, const char *name) {
    for (int i = 0; i < n; i++) if (!strcmp(acts[i].name, name)) return i;
    return -1;
}
int home_mood_named(const char *name) { return named(MOODS, HOME_MOODS, name); }
int home_play_named(const char *name) { return named(PLAYS, HOME_PLAYS, name); }

const home_point_t *home_drawing(int drawing, int *count) {
    *count = 0;
    if (drawing < 1 || drawing > (int)(sizeof(DRAWINGS) / sizeof(DRAWINGS[0]))) return NULL;
    *count = DRAWINGS[drawing - 1].count;
    return &POINTS[DRAWINGS[drawing - 1].first];
}

// ─── One step ───

// One thing at a time: what is there goes first, then the new one comes. True as they change.
static bool swap(home_shown_t *o, uint8_t id, float dt, float out, float come) {
    if (o->id == id) {
        o->shown = id ? fminf(o->shown + dt / come, 1) : 0;
        return false;
    }
    o->shown -= dt / out;
    if (o->shown > 0) return false;
    o->shown = 0;
    o->id = id;
    return true;
}

// A mood goes round; a move repeats what it can, then gives way to the mood.
static void go_round(home_rig_t *r, float dt) {
    if (r->act->len > 0) {
        if (r->again > 0 && r->clock >= r->act->hold[1]) {
            r->again--;
            jump_to(r, r->act->hold[0]);
        } else if (r->clock >= r->act->len) {
            home_rig_rest(r);
        }
    }
    if (r->act->len <= 0 && r->clock >= r->act->loop[1]) {
        r->clock = r->act->loop[0] + (r->clock - r->act->loop[1]);
        aim(r);
        // Beats at the loop's very start run again.
        r->last = -1;
        for (int i = 0; i < r->act->beats.count; i++) {
            if (BEATS[r->act->beats.first + i].at < r->clock - dt) r->last = i;
        }
    }
}

static void place_at(home_rig_t *r, const uint8_t *keys, int n, const float *to) {
    for (int i = 0; i < n; i++) r->s[keys[i]] = (home_spring_t){ .at = to[keys[i]] };
}

// What she holds fades out where it is, still in her hands, and only then do the hands move on. A
// new one lights up at full size once they are in place.
static void carry(home_rig_t *r, float *to, float dt) {
    const uint8_t want = (uint8_t)to[HK_PROP];
    if (r->prop.id != want && r->prop.shown > 0.25f && r->has_kept) {
        for (size_t i = 0; i < HOLDING_N; i++) to[HOLDING[i]] = r->kept[i];
    } else if (r->prop.id == want && want) {
        for (size_t i = 0; i < HOLDING_N; i++) r->kept[i] = to[HOLDING[i]];
        r->has_kept = true;
    }
    r->waited = r->prop.id == want && want && r->prop.shown == 0 ? r->waited + dt : 0;
    if ((r->prop.id != want || !want || r->prop.shown > 0 || r->waited > 0.30f) &&
        swap(&r->prop, want, dt, 0.28f, 0.42f)) {
        place_at(r, HOLDING + HOLDING_OWN, HOLDING_N - HOLDING_OWN, to);
    }
    if (swap(&r->sign, (uint8_t)to[HK_SIGN], dt, 0.22f, 0.35f)) {
        static const uint8_t MOVING[] = { HK_ACT_X, HK_ACT_Y, HK_ACT_S };
        place_at(r, MOVING, 3, to);
    }
    swap(&r->hat, (uint8_t)to[HK_HAT], dt, 0.25f, 0.30f);
}

// Where the pen is after a part `k` of the way.
static home_point_t pen_at(const home_drawing_t *d, float k) {
    const home_point_t *p = &POINTS[d->first];
    float left = d->far * k;
    for (int i = 1; i < d->count; i++) {
        const float l = hypotf(p[i].x - p[i - 1].x, p[i].y - p[i - 1].y);
        if (left <= l) {
            const float f = l > 0 ? left / l : 1;
            return (home_point_t){ mixf(p[i - 1].x, p[i].x, f), mixf(p[i - 1].y, p[i].y, f), 0 };
        }
        left -= l;
    }
    return p[d->count - 1];
}

// On the wall the line grows at an even speed, and her hand and eyes are where it is.
static void draw(home_rig_t *r, float *to, float dt) {
    const uint8_t want = (uint8_t)to[HK_DRAW];
    if (swap(&r->drawing, want, dt, 0.6f, 0.35f)) r->ink = to[HK_INK_START];
    if (r->drawing.id && r->drawing.id == want && to[HK_INK] > r->ink) {
        const home_drawing_t *d = &DRAWINGS[want - 1];
        r->ink = fminf(to[HK_INK], r->ink + PEN * dt / d->far);
        const home_point_t p = pen_at(d, r->ink);
        to[HK_R0] = p.x - 0.050f;
        to[HK_R1] = p.y - 0.020f;
        to[HK_R2] = 0.150f;
        to[HK_B_R] = 0.035f;
        to[HK_LOOK_X] = 0.10f + 0.34f * (p.x - 0.30f);
        to[HK_LOOK_Y] = 0.45f * (0.45f - p.y);
        to[HK_SWAY] = 0.30f * (p.x - 0.42f);
    }
    // What hangs on her wall makes room for a sign, her voice, and what she draws herself.
    const bool soon = to[HK_SIGN] > 0 || to[HK_DRAW] > 0 || r->act->talks;
    const bool taken = soon || r->sign.shown > 0 || r->drawing.shown > 0;
    r->wall += ((taken ? 0 : 1) - r->wall) * fminf(1, dt * (soon ? 9 : 3));
}

// She is thrown up, falls, and the landing squashes her.
static void jump_and_land(home_rig_t *r, const float *once, float dt) {
    if (once[0] > 0 && r->y.at <= 0) r->y = (home_spring_t){ 1e-4f, once[0] };
    r->squash.speed -= once[1];
    r->s[HK_FACE].at -= TAU * once[2];
    if (r->y.at > 0) {
        r->y.speed -= GRAVITY * dt;
        r->y.at += r->y.speed * dt;
        if (r->y.at <= 0) {
            r->squash.speed += r->y.speed * 2.6f;
            r->y = (home_spring_t){0};
        }
    }
    pull(&r->squash, r->y.at > 0 ? clampf(r->y.speed * 0.13f, -0.05f, 0.14f) : 0, 2.7f, 0.34f, dt);
    r->squash.at = clampf(r->squash.at, -0.24f, 0.22f);
}

// One voice level drives the light, the head and the hands. In a pause they all settle.
static void speak(home_rig_t *r, float *to, float dt) {
    const bool talks = r->act->talks;
    const float loud = clampf(r->loudness, 0, 1);   // her light, whatever her mood
    r->level += (loud - r->level) * fminf(1, dt * (loud > r->level ? 26 : 15));
    r->talk += ((loud > 0.05f ? 1 : 0) - r->talk) * fminf(1, dt * (loud > 0.05f ? 7 : 2.2f));
    r->slow += (r->level - r->slow) * fminf(1, dt * 9);
    r->said_at = (r->said_at + HOME_VOICE_STEPS - 1) % HOME_VOICE_STEPS;
    r->said[r->said_at] = clampf((r->level - 0.62f * r->slow) * 1.75f, 0, 1);
    if (!talks) return;
    for (int h = 0; h < 2; h++) {
        const float side = h ? 1 : -1;
        const float quiet[3] = { side * 0.200f, 0.150f, 0.120f };
        float *hand = &to[h ? HK_R0 : HK_L0];
        for (int i = 0; i < 3; i++) hand[i] = mixf(quiet[i], hand[i], r->talk);
        hand[0] += side * 0.030f * r->level;
        hand[1] += 0.050f * r->level;
    }
    to[HK_TILT] *= r->talk;
    to[HK_LEAN] *= r->talk;
    to[HK_LOOK_Y] -= 0.09f * r->level * r->talk;
    to[HK_RISE] += 0.014f * r->level;
}

static void follow(home_rig_t *r, const float *to, float dt) {
    const float hz = to[HK_HZ] > 0 ? to[HK_HZ] : r->act->hz;
    const float *place = PLACES[(int)to[HK_PLACE]];
    pull(&r->x, place[0], 0.8f, 1, dt);
    pull(&r->z, place[1], 0.8f, 1, dt);
    for (int i = 0; i < HK_L0; i++) {
        if (SPEED[i] > 0) {
            pull(&r->s[i], to[i], SPEED[i], 0.92f, dt);
        } else {   // the head follows a little later than the body
            const bool head = i == HK_TILT || i == HK_LOOK_X || i == HK_LOOK_Y;
            pull(&r->s[i], to[i], head ? hz * 0.92f : hz, 0.72f, dt);
        }
    }
    for (int i = HK_L0; i < HOME_CONTROLS; i++) pull(&r->s[i], to[i], hz * 1.15f, 0.62f, dt);
    pull(&r->lag, clampf(-r->s[HK_SWAY].speed * 0.35f, -0.2f, 0.2f), 1.6f, 0.4f, dt);
}

// The quick movements of one act fade out before those of the next fade in.
static void shiver(home_rig_t *r, float dt) {
    const home_act_t *a = r->act;
    const bool any_time = a->quick[1] <= a->quick[0];
    const home_act_t *runs =
        a->buzz.count && (any_time || (r->clock > a->quick[0] && r->clock < a->quick[1])) ? a : NULL;
    if (r->buzz == runs) {
        r->buzz_shown += (1 - r->buzz_shown) * fminf(1, dt * 5);
        return;
    }
    r->buzz_shown -= dt * 6;
    if (r->buzz_shown <= 0) {
        r->buzz_shown = 0;
        r->buzz = runs;
    }
}

static void tick(home_rig_t *r, float dt) {
    r->time += dt;
    if (r->time >= ROUND) r->time -= ROUND;
    r->clock += dt;
    go_round(r, dt);
    float once[3] = {0};   // hop, thump, spin
    const int now = last_beat(r->act, r->clock);
    if (now > r->last) {
        const home_beat_t *b = &BEATS[r->act->beats.first + now];
        for (int i = 0; i < b->count; i++) {
            const home_set_t *s = &SETS[b->first + i];
            if (s->key >= HK_HOP && s->key <= HK_SPIN) once[s->key - HK_HOP] = s->v;
        }
        r->last = now;
        aim(r);
    }
    float to[HK_COUNT];
    memcpy(to, r->target, sizeof(to));
    for (int i = 0; i < r->act->waves.count; i++) {
        const home_wave_t *w = &WAVES[r->act->waves.first + i];
        to[w->key] += wave_at(w, r->time);
    }
    carry(r, to, dt);
    draw(r, to, dt);
    jump_and_land(r, once, dt);
    speak(r, to, dt);
    follow(r, to, dt);
    shiver(r, dt);
}

void home_rig_init(home_rig_t *r, int mood) {
    memset(r, 0, sizeof(*r));
    for (int i = 0; i < HOME_CONTROLS; i++) r->s[i].at = REST[i];
    r->x.at = PLACES[0][0];
    r->z.at = PLACES[0][1];
    r->wall = 1;
    home_rig_mood(r, mood);
    for (int i = 0; i < 240; i++) tick(r, STEP);   // into the pose, before anybody looks
    r->time = 0;
    home_rig_mood(r, mood);
}

void home_rig_step(home_rig_t *r, float dt) {
    r->over += fminf(dt, 0.1f);
    for (; r->over >= STEP; r->over -= STEP) tick(r, STEP);
}

// ─── What to draw ───

typedef struct { float at[HK_COUNT]; float stretch; } now_t;

// A point of her body, swayed, stretched and leaning.
static home_vec_t bend(const now_t *n, float x, float y, float z) {
    return (home_vec_t){ x + n->at[HK_SHAKE] + n->at[HK_SWAY] * y * 1.7f, y * n->stretch,
                         z + n->at[HK_LEAN] * y * y * 2 };
}

static void arm(const home_rig_t *r, const now_t *n, int h, home_arm_t *a) {
    const float side = h ? 1 : -1, *v = n->at, *hand = &v[h ? HK_R0 : HK_L0];
    const float out = v[h ? HK_B_R : HK_B_L], hang = v[h ? HK_D_R : HK_D_L];
    const float rise = v[HK_RISE];
    a->tucked = v[h ? HK_TUCK_R : HK_TUCK_L];
    a->folded = smooth(0.10f, 0.22f, hand[2]);
    const home_vec_t s = bend(n, side * mixf(0.070f, 0.094f, a->folded),
                              mixf(0.292f, 0.312f, a->folded) + rise * 0.9f,
                              mixf(0.012f, 0.052f, a->folded));
    const home_vec_t p = {
        hand[0] + v[HK_SHAKE] + v[HK_SWAY] * hand[1] * 1.7f,
        fmaxf(hand[1] * mixf(1, n->stretch, 0.7f) + rise * 0.55f - r->y.speed * 0.030f, 0.050f),
        hand[2] + v[HK_LEAN] * hand[1] * hand[1] * 2,
    };
    // The elbow stands out of the middle; the point that bends the arm through it is twice as far.
    a->shoulder = s;
    a->hand = p;
    a->elbow.x = (s.x + p.x) / 2 + 2 * side * 0.80f * out;
    a->elbow.y = (s.y + p.y) / 2 - 2 * hang * out;
    a->elbow.z = (s.z + p.z) / 2 +
                 2 * mixf(mixf(0.05f, 0.30f, a->folded), -0.55f, fminf(1, a->tucked)) * out;
}

static float chance(float n) {
    const float s = sinf(n * 91.7f) * 4373.5f;
    return s - floorf(s);
}
static float lid_at(float s) { return 1 - smooth(0, 0.06f, s) * (1 - smooth(0.09f, 0.17f, s)); }

// Now and then, sometimes twice; never while her eyes are a line or she stares.
static float blink(const home_rig_t *r, const now_t *v) {
    const float n = floorf(r->time / 3.3f), s = r->time - n * 3.3f - 0.6f - 1.8f * chance(n);
    const float twice = chance(n + 7) > 0.7f ? lid_at(s - 0.24f) : 1;
    return mixf(fminf(lid_at(s), twice), 1, fmaxf(v->at[HK_CURVE], v->at[HK_OPEN]));
}

void home_rig_frame(const home_rig_t *r, home_frame_t *f) {
    now_t n = {0};
    float *v = n.at;
    for (int i = 0; i < HOME_CONTROLS; i++) v[i] = r->s[i].at;
    if (r->buzz) {
        for (int i = 0; i < r->buzz->buzz.count; i++) {
            const home_wave_t *w = &WAVES[r->buzz->buzz.first + i];
            v[w->key] += r->buzz_shown * wave_at(w, r->time);
        }
    }
    for (size_t i = 0; i < sizeof(UNIT); i++) v[UNIT[i]] = clampf(v[UNIT[i]], 0, 1);
    const float hop = fabsf(v[HK_BOUNCE]), rise = v[HK_RISE], s = 1 + r->squash.at + hop * 0.5f;
    n.stretch = s;

    memset(f, 0, sizeof(*f));
    f->time = r->time;
    f->stand = (home_vec_t){ r->x.at, -0.55f + r->y.at + fmaxf(v[HK_HOVER], 0) + hop, r->z.at };
    f->face = v[HK_FACE];
    f->roll = v[HK_ROLL];
    f->width = 1 / sqrtf(s);
    f->base = bend(&n, 0, 0.150f, 0);
    f->base.y = fmaxf(f->base.y, 0.142f);
    f->neck = bend(&n, 0, 0.345f + rise, 0);
    f->head = bend(&n, 0, 0.520f + rise * 1.15f, 0);
    f->head.y += 0.004f * sinf(r->time * 1.9f);
    f->head_size = (home_vec_t){ 0.300f * f->width, 0.192f * s, 0.245f * f->width };
    f->look_x = v[HK_LOOK_X];
    f->look_y = v[HK_LOOK_Y];
    f->tilt = v[HK_TILT] + v[HK_SWAY] * 0.8f + r->lag.at;
    const float open = clampf(v[HK_EYES], 0, 1.3f) * blink(r, &n);
    for (int h = 0; h < 2; h++) {
        arm(r, &n, h, &f->arm[h]);
        const float side = v[h ? HK_SIDE_R : HK_SIDE_L];
        f->eye[h] = (home_eye_t){ open, v[HK_CURVE] * (1 - side), side, fmaxf(v[h ? HK_SIZE_R : HK_SIZE_L], 0.3f) };
    }
    f->bend = v[HK_BEND];
    f->sharp = v[HK_SHARP];
    f->round = v[HK_ROUND];
    f->lid = v[HK_LID];
    f->slant = v[HK_SLANT];
    f->gaze = v[HK_GAZE];
    f->cross = v[HK_CROSS];
    f->mouth = v[HK_MOUTH];
    f->blush = v[HK_BLUSH];
    f->glasses = v[HK_GLASSES];
    f->tear = v[HK_TEAR];
    f->light = v[HK_LIGHT];
    f->warm = v[HK_WARM];

    const float py = v[HK_PROP_Y];
    f->prop = r->prop.id;
    f->prop_shown = r->prop.shown;
    f->prop_size = v[HK_PROP_S];
    f->prop_x = v[HK_PROP_X] + v[HK_SWAY] * py * 1.7f;
    f->prop_y = py * mixf(1, s, 0.7f) + rise * 0.55f;
    f->prop_z = v[HK_PROP_Z] + v[HK_LEAN] * py * py * 2;
    f->prop_turn = v[HK_PROP_TURN] + v[HK_SWAY];
    f->sign = r->sign.id;
    f->sign_shown = smooth(0, 1, r->sign.shown);
    f->fall = v[HK_FALL];
    f->act_x = v[HK_ACT_X];
    f->act_y = v[HK_ACT_Y];
    f->act_s = v[HK_ACT_S];
    f->hat = r->hat.id;
    f->hat_shown = smooth(0, 1, r->hat.shown);
    f->door = v[HK_DOOR];
    f->disco = v[HK_DISCO];
    f->shelf = v[HK_SHELF];
    f->shelf_x = v[HK_SHELF_X];
    f->shelf_y = v[HK_SHELF_Y];
    f->drawing = r->drawing.id;
    f->ink = r->drawing.id ? DRAWINGS[r->drawing.id - 1].far * r->ink : 0;
    f->ink_light = smooth(0, 1, r->drawing.shown);
    f->wall = r->wall;
    f->voice = r->level;
    f->talk = r->talk;
    for (int i = 0; i < HOME_VOICE_SAID; i++) f->said[i] = r->said[(r->said_at + i * 4) % HOME_VOICE_STEPS];
}

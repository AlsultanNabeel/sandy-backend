#pragma once
// How the Sandy who lives inside the screen moves: numbers and springs, no drawing and nothing of
// ESP-IDF or LVGL, so the tests run it on a computer. The poses are the app's own table
// (ios/SandyApp/Resources/sandy_poses.json), turned into C at build time by tools/home_poses.py.
//
// Units are hers: the floor is y = 0, the top of her head near 0.72, x right on the screen, z
// towards you.

#include <stdbool.h>
#include <stdint.h>

#include "sandy_home_names.h"   // written by the build: HK_*, PROP_*, SIGN_*, HAT_*, HOME_MOOD_*, HOME_PLAY_*

typedef struct { float x, y, z; } home_vec_t;
typedef struct { float at, speed; } home_spring_t;
// A prop, a sign, a hat, a drawing: one at a time; `shown` is how much of it there is, 0..1.
typedef struct { uint8_t id; float shown; } home_shown_t;

#define HOME_VOICE_STEPS 130   // her voice's last second and a bit, a level for each step
#define HOME_VOICE_SAID  32    // how many of them a frame carries, four steps apart

struct home_act;

typedef struct {
    float time, over;
    home_spring_t s[HOME_CONTROLS];
    home_spring_t x, z, y;          // where she stands, and how high she jumped
    home_spring_t squash, lag;      // squash and stretch; her head follows a sway a little late
    home_shown_t prop, sign, hat, drawing;
    float ink;                      // how much of the drawing there is
    float wall;                     // how much room her wall has for what hangs on it
    const struct home_act *mood, *act, *buzz;   // her mood; it, or the move over it; whose quick movements
    float buzz_shown;
    float clock, back;
    int last, again;
    float target[HK_COUNT];
    float kept[16];
    bool has_kept;
    float waited;
    float loudness, level, slow, talk;
    float said[HOME_VOICE_STEPS];
    int said_at;
} home_rig_t;

typedef struct { home_vec_t shoulder, elbow, hand; float folded, tucked; } home_arm_t;
typedef struct { float open, line, side, size; } home_eye_t;

// What to draw now. In her space, but `stand`, where she stands in the room.
typedef struct {
    float time;
    home_vec_t stand, base, neck, head, head_size;
    float face, roll, width;
    float look_x, look_y, tilt;
    home_arm_t arm[2];              // left, right on the screen
    home_eye_t eye[2];
    float bend, sharp, round, lid, slant, gaze, cross;
    float mouth, blush, glasses, tear, light, warm;
    uint8_t prop, sign, hat, drawing;
    float prop_shown, prop_size, prop_x, prop_y, prop_z, prop_turn;
    float sign_shown, fall, act_x, act_y, act_s;
    float hat_shown;
    float door, disco, shelf, shelf_x, shelf_y;
    float ink, ink_light, wall;     // ink: the length drawn so far
    float voice, talk;
    float said[HOME_VOICE_SAID];
} home_frame_t;

typedef struct { float x, y; uint8_t pen; } home_point_t;   // pen: 0 moves, 1 light, 2 green

void home_rig_init(home_rig_t *r, int mood);
// Her mood; a move or a scene under way ends at once.
void home_rig_mood(home_rig_t *r, int mood);
// A small move or a scene (HOME_PLAY_*), then back to her mood. `seconds` longer than its own
// length repeats the part of it that can.
void home_rig_play(home_rig_t *r, int play, float seconds);
// A move under way ends and she goes on with her mood.
void home_rig_rest(home_rig_t *r);
bool home_rig_playing(const home_rig_t *r);
// How long a play lasts when asked for `seconds`.
float home_play_seconds(int play, float seconds);
void home_rig_step(home_rig_t *r, float dt);
void home_rig_frame(const home_rig_t *r, home_frame_t *f);

int home_mood_named(const char *name);   // -1 for one she does not know
int home_play_named(const char *name);
// The line of a drawing (home_frame_t.drawing, from 1).
const home_point_t *home_drawing(int drawing, int *count);

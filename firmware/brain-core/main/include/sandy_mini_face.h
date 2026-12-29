#pragma once
#include <stdbool.h>
#include <stdint.h>

// A small Sandy: her two eyes (a dark socket with a cyan ring, a cyan iris, a dark pupil
// under a glint) and her thin cyan smile, for screens that cover the big face. The screen
// panel keeps one. LVGL objects: build, move and tick it only on the
// LVGL task.

struct _lv_obj_t;

typedef struct {
    struct _lv_obj_t *box;        // holds the rest; move or hide this
    struct _lv_obj_t *eye[2];     // the sockets
    struct _lv_obj_t *pupil[2];
    struct _lv_obj_t *mouth;      // NULL when built without one
    int16_t d;                    // a socket's width
    int16_t open_h;               // a socket's height when open
    int64_t next_blink_ms;
    struct _lv_obj_t *head;       // the new look: her head and its two eyes of light, NULL
    struct _lv_obj_t *light[2];   // until she first wears it
    bool new_look;
} mini_face_t;

// `d` is a socket's width in px (12..96). The box is 2d + d/5 wide; with a mouth it is
// about 1.6d tall, without one d tall. Built hidden.
void mini_face_build(mini_face_t *f, struct _lv_obj_t *parent, int d, bool mouth);

// Which of her two looks she has (sandy_face.h); call it before she is shown.
void mini_face_dress(mini_face_t *f, bool new_look);

// Eyes open from a line, after `delay_ms`.
void mini_face_open(mini_face_t *f, uint32_t delay_ms);

// Eyes shut to a line (an exit).
void mini_face_close(mini_face_t *f);

// Pupils `dx`, `dy` px from the centre of the iris, held inside it.
void mini_face_look(mini_face_t *f, int dx, int dy);

// Blinks now and then while the box is shown; call it every 100 ms or so.
void mini_face_tick(mini_face_t *f, int64_t now_ms);

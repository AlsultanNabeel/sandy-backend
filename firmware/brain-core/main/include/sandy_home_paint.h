#pragma once
// Draws the Sandy who lives inside the screen, in her home, straight into any rectangle of a
// 240×240 RGB565 picture: no frame buffer, and nothing of ESP-IDF or LVGL (the tests run the same
// code on a computer). Flat shapes from the numbers of sandy_home_rig.h, over a still picture of
// her room.

#include <stddef.h>
#include <stdint.h>

#include "sandy_home_rig.h"

#define HOME_SIDE 240

typedef struct { int16_t x1, y1, x2, y2; } home_rect_t;   // both ends in; empty when x2 < x1

typedef struct home_paint home_paint_t;

// What hangs on her wall: how light each pixel is, `w` by `h`, kept by the caller.
typedef struct { const uint8_t *light; int16_t x, y, w, h; } home_wall_t;

size_t home_paint_size(void);
// `room`: 256 colours of three bytes, then HOME_SIDE × HOME_SIDE of them; kept by the caller.
void home_paint_init(home_paint_t *p, const uint8_t *room);
// NULL takes it off the wall.
void home_paint_wall(home_paint_t *p, const home_wall_t *wall);
// The frame to draw from now on. Returns what to redraw: where she is now and where she was.
home_rect_t home_paint_frame(home_paint_t *p, const home_frame_t *f);
// `area` of the frame into `out`, whose first pixel is the area's and whose rows are `stride`
// pixels apart. `swap`: high byte first, as the panel wants it.
void home_paint(home_paint_t *p, home_rect_t area, uint16_t *out, int stride, int swap);

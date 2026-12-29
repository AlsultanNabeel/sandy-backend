#pragma once
// The Sandy who lives inside the screen, as one LVGL object over the whole of it: her rig
// (sandy_home_rig.h) stepped by a timer of its own, painted (sandy_home_paint.h) straight into
// LVGL's strips. Nothing of her is in memory while she is not on. The LVGL task only, but home_on.

#include <stdbool.h>

#include "lvgl.h"

// Puts her on the screen, drawn just before `over` and what comes after it. False with no memory
// for her: nothing changed.
bool home_open(lv_obj_t *over);
void home_close(void);
bool home_on(void);   // from any task

// HOME_MOOD_*, HOME_PLAY_* (sandy_home_rig.h). A play lasts `ms`, or as long as it is for 0;
// returns how long that is.
void home_mood(int mood);
int  home_play(int play, int ms);
void home_rest(void);
// What hangs on her wall, over her head: "7:45\nthe reminder" in light, "" for nothing.
void home_wall(const char *text);
// Asleep she moves slowly: fewer pictures a second.
void home_slow(bool slow);

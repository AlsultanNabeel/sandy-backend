#pragma once
#include "sandy_types.h"
#include "esp_err.h"
#include <stdbool.h>

esp_err_t face_init(void);
void      face_set_mood(sandy_mood_t mood);
// An app-chosen mood; the stuck-expression watchdog leaves it alone until
// FACE_APP_MOOD_TTL_MS or the robot's own next expression.
void      face_set_mood_from_app(sandy_mood_t mood);
// A mood by its name on the wire ("happy", "sad", …); false for an unknown name.
bool      face_mood_by_name(const char *name, sandy_mood_t *out);

// Which look she has: the Sandy who lives inside the screen, or (off, until he turns it on) the
// face she always had. Kept in NVS. From any task; she changes within a moment, whatever she does.
void      face_set_new_look(bool on);
bool      face_new_look(void);

// Transient expressions that outlive their session are dropped by the face itself,
// so a missed `false` (e.g. on a failure path) can't leave her frozen.
void      face_set_session_active(bool active);

// Status line at the bottom ("" clears). Latin only: the font has no Arabic.
// Any task may call it; the LVGL task draws.
void      face_set_banner(const char *text);

// Focus countdown: a ring on the screen's edge around her face, the time under it and a dot
// for each planned round (`rounds`, 0 for none), the first `rounds_done` filled.
// phase: 0 off, 1 focus, 2 break. Only stores state; the LVGL task draws.
void      face_set_focus(int phase, int remaining_sec, int total_sec, int rounds, int rounds_done);

// What he is focusing on (UTF-8, "" for none), one line above her brows during a session.
// Any task may call it; the LVGL task draws.
void      face_set_focus_label(const char *text);

// What she is busy with (`busy`, features/robot_busy): up to FACE_BUSY_LINES short lines, shown
// one at a time in a pill above her brows; n = 0 takes it away. From any task.
#define FACE_BUSY_LINES 3
void      face_set_busy(const char *const *lines, int n);

// A small move between tasks (`idle`, features/idle_life): `move` names it ("sneeze", "fly",
// "welcome"...; one she lacks is skipped unless a line comes with it) or a scene of moves joined
// with "+" ("sigh+fly:14000"), `line` ("" for none) shows in that pill for `ms`, and the move
// lasts about `ms` too. She plays it by herself; never over a call (but "welcome"), the app's
// mood, a focus session or a reaction of hers, unless `talk`: a move of her answer in a chat or a
// call, which gives way only to the app's mood or a focus session. From any task.
void      face_idle_beat(const char *move, const char *line, int ms, bool talk);
// What she may play by herself until the next beat (0.13.19): `moves` comma separated (a repeat
// weighs more), a rest of about `gap_ms` after each move, for `for_ms` from now. A new fill
// replaces the last; "still" or an empty one ends it. From any task.
void      face_idle_fill(const char *moves, int gap_ms, int for_ms);
// What hangs on the new look's wall: his next reminder ("7:45\ncall her"), "" for none. It comes down by itself when
// the server has not said it for a while. From any task.
void      face_set_wall(const char *line);

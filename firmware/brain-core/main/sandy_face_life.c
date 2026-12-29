// Which small move plays, and when: the server's beats, scenes and fills, and the timer that runs
// them. What a move looks like is sandy_face_moves.c's.

#include "sandy_face_priv.h"
#include "sandy_home.h"
#include "sandy_home_rig.h"
#include "sandy_screen_text.h"

#include <stdlib.h>   // atoi for a scene step's ms
#include <string.h>

#include "esp_log.h"
#include "esp_random.h"
#include "esp_timer.h"

static const char *TAG = "face";

// ─── Her small moves between tasks (`idle`, features/idle_life) ───
// The server picks a move every few minutes and names it; she plays it here by herself, a frame
// every LIFE_TICK_MS, with blink, drift and breathing waiting until it ends. A line with it
// shows in the busy pill (when no busy line is up) for the beat's `ms`.
// Over the radio the server sends a hum every minute, each one longer than the gap, so she hums
// all through the station; a hum lasts its beat's `ms`, never longer than this.
#define LIFE_HUM_MAX_MS    120000
// A beat's `ms` is how long the server wants it (0: the move once). A move that can go on (S)
// plays that long, up to `max`; one with an end (R) plays again until the time is up, at most
// `max` in all. So the server's eight seconds are a short scene, not a two-second blip.
static const struct { const char *name; life_t move; uint16_t ms; uint32_t max; char kind; } LIFE_MOVES[] = {
    {"look_around", LIFE_LOOK_AROUND, 2800,  8400, 'R'}, {"wink",      LIFE_WINK,      1200,   2400, 'R'},
    {"yawn",        LIFE_YAWN,        3000,  3000, 'R'}, {"stretch",   LIFE_STRETCH,   2400,   2400, 'R'},
    {"hum",         LIFE_HUM,         5000, LIFE_HUM_MAX_MS, 'S'}, {"sneeze",   LIFE_SNEEZE,    2200,   4400, 'R'},
    {"hiccup",      LIFE_HICCUP,      2700,  8100, 'R'}, {"fly",       LIFE_FLY,       4000,  20000, 'S'},
    {"giggle",      LIFE_GIGGLE,      2000,  8000, 'S'}, {"dizzy",     LIFE_DIZZY,     3000,   6000, 'R'},
    {"peek",        LIFE_PEEK,        3000,  3000, 'R'}, {"look_door", LIFE_LOOK_DOOR, 3000,   6000, 'R'},
    {"welcome",     LIFE_WELCOME,     3000,  3000, 'R'}, {"bounce",    LIFE_BOUNCE,    2000,   4000, 'R'},
    {"party",       LIFE_PARTY,       4500, 12000, 'S'}, {"crescent",  LIFE_CRESCENT,  5000,  10000, 'S'},
    {"think",       LIFE_THINK,       2800,  2800, 'R'}, {"startle",   LIFE_STARTLE,   1600,   1600, 'R'},
    {"shy",         LIFE_SHY,         2600,  2600, 'R'}, {"side_eye",  LIFE_SIDE_EYE,  2600,   5200, 'R'},
    {"sigh",        LIFE_SIGH,        2600,  2600, 'R'}, {"peekaboo",  LIFE_PEEKABOO,  2200,   6600, 'R'},
    {"shiver",      LIFE_SHIVER,      1800,  6000, 'S'}, {"nod_off",   LIFE_NOD_OFF,   3600,   3600, 'R'},
    {"cross_eyed",  LIFE_CROSS_EYED,  2600,  5200, 'R'}, {"bubble",    LIFE_BUBBLE,    3600,  10800, 'R'},
    {"dance",       LIFE_DANCE,       3600, 15000, 'S'}, {"stare",     LIFE_STARE,     3000,   3000, 'R'},
    {"wonder",      LIFE_WONDER,      2800,  8000, 'S'}, {"nod",       LIFE_NOD,       2200,   4400, 'R'},
    {"blanket",     LIFE_BLANKET,     6000, 20000, 'S'}, {"sleep",     LIFE_SLEEP,     3500,   3500, 'R'},
};
// The new look's scenes of real work (a reminder kept, a search) are moves only it has: a life_t
// from here up is LIFE_HOME + HOME_PLAY_*. The old look skips them, as any move it does not know.
#define LIFE_HOME          100
#define LIFE_HOME_MAX_MS   30000   // a search goes on until its end is told, or this long
#define LIFE_LINE_MIN_MS   2000
#define LIFE_LINE_MAX_MS   15000
// Woken from a doze for a move, she dozes off again this long after it, not the full
// FACE_SLEEP_AFTER_MS. Longer than the server's gap between moves by day, so her moves, not her
// sleepy face, are what he sees; in his quiet hours no move comes and she dozes.
#define LIFE_DOZE_AGAIN_MS 180000
// A scene: moves the server joins with "+" ("sigh+look_around+fly:14000"), one after another,
// each for its own ":ms" (or once). At most this many.
#define LIFE_CHAIN_MAX     6
// Between the server's beats (a minute apart) she keeps going by herself (0.13.19): the beat's
// `fill` names moves she may play, a short rest (`gap`, from LIFE_FILL_GAP_MIN_MS) after each, one
// at random for LIFE_FILL_MS, never the same twice running, until `for` runs out (at most
// LIFE_FILL_FOR_MAX_MS, so a server or robot gone quiet never leaves her moving for ever).
#define LIFE_FILL_MAX         16
#define LIFE_FILL_MS          6000
#define LIFE_FILL_GAP_MIN_MS  800
#define LIFE_FILL_FOR_MAX_MS  180000
static life_t    s_life_pending = LIFE_NONE;   // from the link's task, under s_mutex
static int       s_life_pending_ms;
static bool      s_life_pending_talk;          // sent by her answer in a chat or a call
static life_t    s_chain_pending[LIFE_CHAIN_MAX];
static int       s_chain_pending_ms[LIFE_CHAIN_MAX];
static int       s_chain_pending_n;
static bool      s_life_stop;                  // "still": the move under way ends (under s_mutex)
static life_t    s_fill_pending[LIFE_FILL_MAX];  // a beat's fill, from the link's task, under s_mutex
static int       s_fill_pending_n, s_fill_pending_gap, s_fill_pending_for;
static bool      s_fill_pending_set;
static bool      s_fill_stop;                  // "still": the fill ends too (under s_mutex)
static life_t    s_fill[LIFE_FILL_MAX];        // the fill in force (LVGL task only)
static int       s_fill_n, s_fill_gap_ms;
static int64_t   s_fill_until_ms, s_fill_next_ms;
static life_t    s_fill_last = LIFE_NONE;
static char      s_glance_pending[128];        // the server sends at most 32 characters
static life_t    s_life = LIFE_NONE;           // the move playing (LVGL task only)
static int64_t   s_life_start_ms;
static int       s_life_dur;
static int       s_life_reps;                  // times the move plays again before it ends
static bool      s_life_talk;                  // her answer's move: it may play over a call
static life_t    s_chain[LIFE_CHAIN_MAX];      // the scene's moves still to come
static int       s_chain_ms[LIFE_CHAIN_MAX];
static int       s_chain_n, s_chain_at;
volatile bool s_life_on;                // a move plays: blink, drift and breathing wait
char      s_glance_text[128];
int64_t   s_glance_until_ms;
bool      s_glance_dirty;

// Back to her face as it was: everything a move touched, and the look of her mood.
static void life_end(void) {
    if (s_life == LIFE_NONE) return;
    s_life = LIFE_NONE;
    s_life_on = false;
    if (home_on()) home_rest();
    life_shift(0, 0);
    life_pupils(0, 0);
    lv_obj_add_flag(s_fly, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_bubble, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_blanket, LV_OBJ_FLAG_HIDDEN);
    for (int i = 0; i < CONFETTI_N; i++) lv_obj_add_flag(s_confetti[i], LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_moon, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_moon_cut, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_star, LV_OBJ_FLAG_HIDDEN);
    if (!s_session_live) apply_look(s_mood);   // a call's own face is the call's
}

// Whether a move may start now: never over a call (but his welcome home, or a move of her answer),
// the app's mood, a focus session or one of her reactions.
static bool life_allowed(life_t move, bool talk) {
    if (s_mood_from_app || s_focus_phase != 0) return false;
    if (talk) return true;   // her answer's move: in the chat or over the call it belongs to
    if (s_session_live) return move == LIFE_WELCOME;
    return s_mood == MOOD_IDLE || s_mood == MOOD_SLEEPY;
}

// One move of a beat or a scene, `ms` long as LIFE_MOVES allows (0: once).
static void life_play(life_t move, int ms, int64_t now) {
    int base = 3000, max = move >= LIFE_HOME ? LIFE_HOME_MAX_MS : 3000;
    char kind = 'R';
    int play = move >= LIFE_HOME ? (int)move - LIFE_HOME : -1;
    for (size_t i = 0; i < sizeof(LIFE_MOVES) / sizeof(LIFE_MOVES[0]); i++) {
        if (LIFE_MOVES[i].move == move) {
            base = LIFE_MOVES[i].ms;
            max = (int)LIFE_MOVES[i].max;
            kind = LIFE_MOVES[i].kind;
            if (home_on()) play = home_play_named(LIFE_MOVES[i].name);
        }
    }
    if (ms > max) ms = max;
    s_life_dur = base;
    s_life_reps = 0;
    if (kind == 'S' && ms > base) s_life_dur = ms;
    if (kind == 'R' && ms >= 2 * base) s_life_reps = ms / base - 1;
    if (play >= 0) {   // the new look plays it whole, repeats and all, by itself
        s_life_dur = home_play(play, ms);
        s_life_reps = 0;
        s_life = move;
        s_life_start_ms = now;
        s_life_on = true;
        return;
    }
    if (!s_session_live) apply_look(MOOD_IDLE);   // every move starts from her resting face
    // Her eyes are the move's now: whatever blink, glance or eye change was under way stops,
    // and they open at once (woken from a doze, she is up straight away).
    lv_anim_del(s_eye_l, NULL);
    lv_anim_del(s_eye_r, NULL);
    lv_anim_del(s_pupil_l, NULL);
    lv_anim_del(s_pupil_r, NULL);
    if (!s_session_live) life_eyes(100, 100);
    s_life = move;
    s_life_start_ms = now;
    s_life_phase = -1;
    s_life_on = true;
}

// A beat: `line_ms` for its line in the pill, `move_ms` for the move (or the scene's first).
static void life_start(life_t move, int line_ms, int move_ms, bool talk, int64_t now) {
    life_end();
    s_chain_n = s_chain_at = 0;
    if (!life_allowed(move, talk)) {
        ESP_LOGI(TAG, "idle move %d skipped: she is not idle", (int)move);
        return;
    }
    if (s_glance_pending[0]) {
        if (line_ms < LIFE_LINE_MIN_MS) line_ms = LIFE_LINE_MIN_MS;
        if (line_ms > LIFE_LINE_MAX_MS) line_ms = LIFE_LINE_MAX_MS;
        memcpy(s_glance_text, s_glance_pending, sizeof(s_glance_text));
        s_glance_until_ms = now + line_ms;
        s_glance_dirty = true;
    }
    if (s_mood == MOOD_SLEEPY) {   // the move wakes her
        s_mood = MOOD_IDLE;
        g_current_mood = MOOD_IDLE;
    }
    int64_t doze = now - FACE_SLEEP_AFTER_MS + LIFE_DOZE_AGAIN_MS;
    if (s_last_active_ms < doze) s_last_active_ms = doze;
    s_life_talk = talk;
    life_play(move, move_ms, now);
    // The pill's line is up while she peeks at it, however long the line shows.
    if (move == LIFE_PEEK && s_glance_pending[0] && line_ms > s_life_dur) s_life_dur = line_ms;
}

// The move under way is over: again (R), the scene's next move, or the end.
static void life_next(int64_t now) {
    if (s_life_reps > 0) {
        s_life_reps--;
        life_t move = s_life;
        int dur = s_life_dur;
        life_end();
        life_play(move, 0, now);
        s_life_dur = dur;
        return;
    }
    if (s_chain_at < s_chain_n) {
        life_t move = s_chain[s_chain_at];
        int ms = s_chain_ms[s_chain_at++];
        life_end();
        life_play(move, ms, now);
        return;
    }
    const bool slept = s_life == LIFE_SLEEP;
    life_end();
    if (slept) {   // she stays asleep: on a call, once it ends
        if (s_session_live) {
            s_sleep_asked = true;
        } else {
            s_mood = MOOD_SLEEPY;
            g_current_mood = MOOD_SLEEPY;
            apply_look(MOOD_SLEEPY);
        }
    }
}

// Nothing plays: after a short rest, one of the fill's moves, while the fill holds. A move she may
// not play now (a call, the app's mood, a focus) waits for the next rest.
static void life_fill_next(int64_t now) {
    if (s_fill_n == 0 || now >= s_fill_until_ms) return;
    if (s_fill_next_ms == 0) {
        s_fill_next_ms = now + s_fill_gap_ms / 2 + (int64_t)(esp_random() % (uint32_t)(s_fill_gap_ms + 1));
        return;
    }
    if (now < s_fill_next_ms) return;
    s_fill_next_ms = 0;
    life_t move = s_fill[esp_random() % (uint32_t)s_fill_n];
    for (int i = 0; i < 4 && move == s_fill_last && s_fill_n > 1; i++) {
        move = s_fill[esp_random() % (uint32_t)s_fill_n];
    }
    s_fill_last = move;
    life_start(move, 0, LIFE_FILL_MS, false, now);
}

// LVGL task, every LIFE_TICK_MS: starts a move the server sent and plays the one under way.
void life_timer_cb(lv_timer_t *t) {
    (void)t;
    int64_t now = esp_timer_get_time() / 1000;
    if (s_life_stop) {   // under s_mutex, as below: "still" (the radio stopped)
        s_life_stop = false;
        s_chain_n = s_chain_at = 0;
        s_life_reps = 0;
        life_end();
    }
    if (s_fill_stop) {   // under s_mutex: "still" ends the fill as well
        s_fill_stop = false;
        s_fill_n = 0;
        s_fill_until_ms = s_fill_next_ms = 0;
    }
    if (s_fill_pending_set) {   // under s_mutex: a beat's fill takes over from the last one
        s_fill_pending_set = false;
        memcpy(s_fill, s_fill_pending, sizeof(s_fill));
        s_fill_n = s_fill_pending_n;
        s_fill_gap_ms = s_fill_pending_gap;
        s_fill_until_ms = now + s_fill_pending_for;
        s_fill_next_ms = 0;
    }
    if (s_life_pending != LIFE_NONE) {   // under s_mutex: the LVGL task holds it here
        life_t move = s_life_pending;
        s_life_pending = LIFE_NONE;
        if (move == LIFE_HUM && s_life == LIFE_HUM && !s_glance_pending[0] && !s_chain_pending_n) {
            // The minute's hum while she hums: it only lasts longer, no jump back to the start.
            int left = s_life_pending_ms > LIFE_HUM_MAX_MS ? LIFE_HUM_MAX_MS : s_life_pending_ms;
            s_life_dur = (int)(now - s_life_start_ms) + left;
        } else if (s_chain_pending_n > 0) {   // a scene: its first move now, the rest after
            life_start(s_chain_pending[0], s_life_pending_ms, s_chain_pending_ms[0],
                       s_life_pending_talk, now);
            if (s_life != LIFE_NONE) {
                for (int i = 1; i < s_chain_pending_n; i++) {
                    s_chain[i - 1] = s_chain_pending[i];
                    s_chain_ms[i - 1] = s_chain_pending_ms[i];
                }
                s_chain_n = s_chain_pending_n - 1;
            }
            s_chain_pending_n = 0;
        } else {
            life_start(move, s_life_pending_ms, s_life_pending_ms, s_life_pending_talk, now);
        }
        s_glance_pending[0] = '\0';   // shown once: a fill move after it is hers alone, no line
    }
    if (s_life == LIFE_NONE) {
        life_fill_next(now);
        return;
    }
    s_fill_next_ms = 0;   // the rest is counted from the end of the move under way
    // A call, the app's mood, a focus session or a reaction of hers came: the move gives way.
    // Her answer's move gives way only to the app's mood or a focus session.
    const bool gives_way = s_life_talk
        ? (s_mood_from_app || s_focus_phase != 0)
        : ((s_session_live && s_life != LIFE_WELCOME) || s_mood_from_app || s_focus_phase != 0 ||
           (s_mood != MOOD_IDLE && !s_session_live));
    if (gives_way) {
        s_chain_n = s_chain_at = 0;
        s_life_reps = 0;
        life_end();
        return;
    }
    int el = (int)(now - s_life_start_ms);
    if (el >= s_life_dur) {
        life_next(now);
        if (s_life == LIFE_NONE) return;
        el = 0;
    }
    if (!home_on()) life_frame(s_life, el, s_life_dur);
}

static life_t life_named(const char *name, size_t len) {
    for (size_t i = 0; i < sizeof(LIFE_MOVES) / sizeof(LIFE_MOVES[0]); i++) {
        if (strlen(LIFE_MOVES[i].name) == len && !strncmp(name, LIFE_MOVES[i].name, len)) {
            return LIFE_MOVES[i].move;
        }
    }
    char own[24];
    if (home_on() && len < sizeof(own)) {
        memcpy(own, name, len);
        own[len] = '\0';
        const int play = home_play_named(own);
        if (play >= 0) return (life_t)(LIFE_HOME + play);
    }
    return LIFE_NONE;
}

void face_idle_beat(const char *move, const char *line, int ms, bool talk) {
    // From the link's task: a bounded wait, as for the banner. The LVGL task starts it.
    if (line == NULL) line = "";
    if (move && !strcmp(move, "still")) {   // the radio stopped: whatever she plays ends
        const bool held = s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(500)) == pdTRUE;
        if (s_mutex && !held) return;
        s_life_stop = true;
        s_life_pending = LIFE_NONE;
        s_chain_pending_n = 0;
        s_fill_stop = true;
        s_fill_pending_set = false;
        s_fill_pending_n = 0;
        if (held) xSemaphoreGive(s_mutex);
        return;
    }
    // A scene: "sigh+look_around+fly:14000", the moves she lacks left out.
    life_t steps[LIFE_CHAIN_MAX];
    int steps_ms[LIFE_CHAIN_MAX], n = 0;
    life_t m = LIFE_NONE;
    if (move && strchr(move, '+')) {
        const char *p = move;
        while (*p && n < LIFE_CHAIN_MAX) {
            const char *end = strchr(p, '+');
            size_t len = end ? (size_t)(end - p) : strlen(p);
            const char *colon = memchr(p, ':', len);
            life_t step = life_named(p, colon ? (size_t)(colon - p) : len);
            if (step != LIFE_NONE) {
                steps[n] = step;
                steps_ms[n++] = colon ? atoi(colon + 1) : 0;
            }
            if (!end) break;
            p = end + 1;
        }
        if (n > 0) m = steps[0];
    } else if (move) {
        m = life_named(move, strlen(move));
    }
    if (m == LIFE_NONE && !line[0]) {   // a move from a newer server, and nothing to say
        ESP_LOGI(TAG, "idle: move %.20s not known here", move ? move : "");
        return;
    }
    const bool locked = s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(500)) == pdTRUE;
    if (s_mutex && !locked) {
        ESP_LOGW(TAG, "idle move dropped: the display is busy");
        return;
    }
    copy_letters(s_glance_pending, sizeof(s_glance_pending), line);
    screen_text_western_digits(s_glance_pending);   // LVGL draws Arabic digits backwards
    s_life_pending_ms = ms;
    s_life_pending_talk = talk;
    s_chain_pending_n = n;
    for (int i = 0; i < n; i++) {
        s_chain_pending[i] = steps[i];
        s_chain_pending_ms[i] = steps_ms[i];
    }
    s_life_pending = m == LIFE_NONE ? LIFE_PEEK : m;   // a line with a move she lacks: she peeks
    if (locked) xSemaphoreGive(s_mutex);
}

void face_idle_fill(const char *moves, int gap_ms, int for_ms) {
    // From the link's task, right after the beat it came with: "fly,bubble,fly,wink", the moves
    // she lacks left out, at most LIFE_FILL_MAX. Empty, or no time: no fill.
    life_t got[LIFE_FILL_MAX];
    int n = 0;
    const char *p = moves ? moves : "";
    while (*p && n < LIFE_FILL_MAX) {
        const char *end = strchr(p, ',');
        size_t len = end ? (size_t)(end - p) : strlen(p);
        life_t m = life_named(p, len);
        if (m != LIFE_NONE) got[n++] = m;
        if (!end) break;
        p = end + 1;
    }
    if (gap_ms < LIFE_FILL_GAP_MIN_MS) gap_ms = LIFE_FILL_GAP_MIN_MS;
    if (for_ms > LIFE_FILL_FOR_MAX_MS) for_ms = LIFE_FILL_FOR_MAX_MS;
    if (for_ms < 0) for_ms = 0;
    const bool locked = s_mutex && xSemaphoreTake(s_mutex, pdMS_TO_TICKS(500)) == pdTRUE;
    if (s_mutex && !locked) {
        ESP_LOGW(TAG, "idle fill dropped: the display is busy");
        return;
    }
    memcpy(s_fill_pending, got, sizeof(life_t) * (size_t)n);
    s_fill_pending_n = for_ms > 0 ? n : 0;
    s_fill_pending_gap = gap_ms;
    s_fill_pending_for = for_ms;
    s_fill_pending_set = true;
    if (locked) xSemaphoreGive(s_mutex);
}

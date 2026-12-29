"""Her two looks and the switch between them (`new_look`): off until he turns it on, from any of
his places, kept over a restart. `sandy_face_switch.c`, the one file that knows of both, runs here
over a stand-in for LVGL and the rest of her; what the server makes of the switch is below it."""
from __future__ import annotations

import ctypes
import re
import subprocess

import pytest
from new_look_host import BRAIN, CC, MAIN, POSES, build

HEADERS = {
    "lvgl.h": """#pragma once
        typedef struct _lv_obj_t lv_obj_t; typedef struct _lv_timer_t lv_timer_t;
        typedef struct { unsigned short full; } lv_color_t;
        void lv_timer_pause(lv_timer_t *t); void lv_timer_resume(lv_timer_t *t);
        #define LV_OBJ_FLAG_HIDDEN 1
        _Bool lv_obj_has_flag(const lv_obj_t *o, int flag);""",
    "nvs.h": """#pragma once
        #include <stdint.h>
        typedef int nvs_handle_t; enum { NVS_READONLY };
        int nvs_open(const char *ns, int mode, nvs_handle_t *h);
        int nvs_get_i32(nvs_handle_t h, const char *key, int32_t *v); void nvs_close(nvs_handle_t h);""",
    "esp_err.h": "#pragma once\ntypedef int esp_err_t; enum { ESP_OK };",
    "esp_log.h": "#define ESP_LOGI(tag, ...) ((void)(tag))\n#define ESP_LOGW ESP_LOGI",
    "esp_timer.h": "#pragma once\n#include <stdint.h>\nint64_t esp_timer_get_time(void);",
    "freertos/FreeRTOS.h": "",
    "freertos/semphr.h": """#pragma once
        typedef void *SemaphoreHandle_t; enum { pdTRUE = 1 };
        #define pdMS_TO_TICKS(ms) (ms)
        #define xSemaphoreTake(m, t) pdTRUE
        #define xSemaphoreGive(m) ((void)(m))""",
}

GLUE = r"""
#include <string.h>
#include "sandy_face_priv.h"
#include "sandy_home.h"
#include "sandy_home_rig.h"
#include "sandy_nvs.h"
#include "nvs.h"

static int64_t ms = 1000;
static int32_t kept = -1;            // what the flash holds; -1: never written
static int level, room = 1, opened, resting, open_now, shown_mood, played, slow;
static char hung[128];

SemaphoreHandle_t s_mutex;
volatile sandy_mood_t s_mood;
volatile bool s_session_live, s_mood_from_app, s_life_on;
volatile int s_focus_phase;
lv_obj_t *s_focus_time, *s_busy;
static int pill;
bool lv_obj_has_flag(const lv_obj_t *o, int flag) { (void)o; (void)flag; return !pill; }

int64_t esp_timer_get_time(void) { return ms * 1000; }
int nvs_open(const char *ns, int mode, nvs_handle_t *h) { (void)ns; (void)mode; *h = 1; return kept < 0; }
int nvs_get_i32(nvs_handle_t h, const char *key, int32_t *v) { (void)h; (void)key; *v = kept; return 0; }
void nvs_close(nvs_handle_t h) { (void)h; }
void nvs_save_deferred(const char *ns, const char *key, nvs_val_kind_t kind, int32_t v) {
    (void)ns; (void)kind;
    if (!strcmp(key, "new_look")) kept = v;
}
void nvs_flush_deferred(void) {}
int voice_output_level(void) { return level; }
static int crashed;
int health_crashes(void) { return crashed; }
void crashes(int n) { crashed = n; }
void lv_timer_pause(lv_timer_t *t) { (void)t; resting++; }
void lv_timer_resume(lv_timer_t *t) { (void)t; resting--; }
void focus_place(bool new_look) { (void)new_look; }
void copy_letters(char *dst, size_t cap, const char *src) { strncpy(dst, src, cap - 1); dst[cap - 1] = 0; }
void screen_text_western_digits(char *s) { (void)s; }

bool home_open(lv_obj_t *over) { (void)over; opened++; open_now = room; return room; }
void home_close(void) { open_now = 0; }
bool home_on(void) { return open_now; }
void home_mood(int mood) { shown_mood = mood; played = -1; }
int home_play(int play, int for_ms) { played = play; return for_ms; }
void home_slow(bool on) { slow = on; }
void home_wall(const char *text) { strcpy(hung, text); }

void boot(int flash, int memory) {
    kept = flash; room = memory; open_now = opened = resting = level = slow = 0;
    s_session_live = s_mood_from_app = s_life_on = false;
    s_mood = MOOD_IDLE;
    s_focus_phase = 0;
    shown_mood = played = -1;
    hung[0] = 0;
    static bool once;
    for (int i = 0; i < 4 && !once; i++) old_look_timer((lv_timer_t *)&once);
    once = true;
    look_init();
}
// The mood timer's turn, every 60 ms.
void pass(int for_ms) {
    static int last = -1;
    for (int64_t end = ms + for_ms; ms < end; ms += 60) {
        if (look_switch()) last = -1;
        if (home_on() && (int)s_mood != last) home_look(s_mood);
        last = home_on() ? (int)s_mood : -1;
        home_follow();
    }
}
void turn(int on) { face_set_new_look(on); }
int saved(void) { return kept; }
int wanted(void) { return face_new_look(); }
int is_on(void) { return open_now; }
int times_opened(void) { return opened; }
int old_resting(void) { return resting; }
void call(int live) { s_session_live = live; }
void speak(int l) { level = l; }
void feel(int mood, int app) { s_mood = (sandy_mood_t)mood; s_mood_from_app = app; }
void busy(int on) { pill = on; }
void focus(int phase) { s_focus_phase = phase; }
void say_wall(const char *t) { face_set_wall(t); }
const char *on_wall(void) { return hung; }
int mood_now(void) { return shown_mood; }
int play_now(void) { return played; }
int is_slow(void) { return slow; }
"""


@pytest.fixture(scope="module")
def her(tmp_path_factory):
    if not CC:
        pytest.skip("no C compiler")
    d = tmp_path_factory.mktemp("switch")
    build(d)   # the names of the new look's moods, made as the build makes them
    for name, text in HEADERS.items():
        (d / name).parent.mkdir(exist_ok=True)
        (d / name).write_text(text, encoding="utf-8")
    # Her moods' names, as sandy_face.c has them.
    face = (MAIN / "sandy_face.c").read_text(encoding="utf-8")
    names = face[face.index("static const struct { const char *name; sandy_mood_t mood; } MOOD_MAP"):]
    names = names[:names.index("void face_set_mood_from_app(")].replace("&& name", "")
    (d / "glue.c").write_text(GLUE + names, encoding="utf-8")
    done = subprocess.run(
        [CC, "-std=gnu17", "-Wall", "-fPIC", "-shared", f"-I{d}", f"-I{MAIN / 'include'}", f"-I{MAIN}",
         str(d / "glue.c"), str(MAIN / "sandy_face_switch.c"), str(MAIN / "sandy_home_rig.c"),
         "-lm", "-o", str(d / "switch.so")],
        capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    lib = ctypes.CDLL(str(d / "switch.so"))
    lib.on_wall.restype = ctypes.c_char_p
    lib.home_mood_named.argtypes = lib.home_play_named.argtypes = [ctypes.c_char_p]
    types = (MAIN / "include/sandy_types.h").read_text(encoding="utf-8")
    moods = re.findall(r"^\s*(MOOD_\w+)", types[types.index("MOOD_IDLE"):types.index("MOOD_COUNT")], re.M)
    lib.moods = {m.removeprefix("MOOD_").lower(): i for i, m in enumerate(["MOOD_IDLE", *moods])} \
        if moods and moods[0] != "MOOD_IDLE" else {m.removeprefix("MOOD_").lower(): i for i, m in enumerate(moods)}
    return lib


def shows(her, name):
    return her.mood_now() == her.home_mood_named(name.encode())


# ─── The switch ───

def test_a_robot_never_told_keeps_the_look_it_had_and_loads_nothing_of_the_new(her):
    her.boot(-1, 1)
    her.pass_ = getattr(her, "pass")
    her.pass_(5000)
    assert not her.wanted() and not her.is_on()
    assert her.times_opened() == 0 and her.old_resting() == 0 and her.saved() == -1


def test_it_turns_at_once_both_ways_and_is_kept_over_a_restart(her):
    run = getattr(her, "pass")
    her.boot(-1, 1)
    her.turn(1)
    run(120)
    assert her.is_on() and her.saved() == 1 and her.old_resting() == 4
    her.boot(her.saved(), 1)
    assert her.is_on()                       # from her first picture on
    her.turn(0)
    run(120)
    assert not her.is_on() and her.saved() == 0 and her.old_resting() == 0
    her.boot(her.saved(), 1)
    assert not her.is_on()


def test_with_no_memory_for_it_the_old_look_stays_and_she_says_so(her):
    run = getattr(her, "pass")
    her.boot(-1, 0)
    her.turn(1)
    run(3000)
    assert not her.is_on() and her.old_resting() == 0
    assert her.times_opened() == 1 and not her.wanted()   # tried once, not every moment


def test_after_two_crashes_in_a_row_she_is_back_in_the_old_look_by_herself(her):
    run = getattr(her, "pass")
    her.crashes(1)
    her.boot(1, 1)
    assert her.is_on()                       # one can be anything
    her.crashes(2)
    her.boot(1, 1)
    run(120)
    assert not her.is_on() and not her.wanted() and her.times_opened() == 0
    assert her.saved() == 0                  # and at her next start, until he turns it on again
    her.turn(1)
    run(120)
    assert her.is_on() and her.saved() == 1
    her.crashes(0)


# ─── What her mood is in the new look ───

def test_a_call_has_a_pose_for_listening_thinking_and_speaking(her):
    run, moods = getattr(her, "pass"), her.moods
    her.boot(1, 1)
    her.feel(moods["curious"], 0)            # the wake word, before the call is open
    run(120)
    assert shows(her, "listening")
    her.call(1)
    her.feel(moods["focused"], 0)
    run(120)
    assert shows(her, "listening")
    her.feel(moods["thinking"], 0)
    run(120)
    assert shows(her, "thinking")
    her.feel(moods["happy"], 0)
    her.speak(40)
    run(120)
    assert shows(her, "speaking")
    her.speak(0)
    run(480)
    assert shows(her, "speaking")            # a breath between two words
    run(1200)
    assert shows(her, "happy")
    her.feel(moods["love"], 0)               # a reply with a mood of its own keeps it
    her.speak(40)
    run(120)
    assert shows(her, "love")


def test_a_mood_he_picks_in_the_app_is_that_mood(her):
    run, moods = getattr(her, "pass"), her.moods
    her.boot(1, 1)
    for name in ("focused", "curious", "sleepy", "grumpy"):
        her.feel(moods[name], 1)
        run(12000)
        assert shows(her, name) and her.play_now() == -1, name


def test_dozing_off_she_sleeps_slowly_and_wakes_with_her_next_mood(her):
    run, moods = getattr(her, "pass"), her.moods
    her.boot(1, 1)
    her.feel(moods["sleepy"], 0)
    run(3000)
    assert shows(her, "sleepy") and her.play_now() == -1
    run(9000)
    assert her.play_now() == her.home_play_named(b"sleep") and her.is_slow()
    her.feel(moods["idle"], 0)
    run(120)
    assert shows(her, "idle") and her.play_now() == -1 and not her.is_slow()


# ─── The wall ───

def test_the_wall_has_his_reminder_or_nothing(her):
    run = getattr(her, "pass")
    her.boot(1, 1)
    run(120)
    assert her.on_wall() == b""
    her.say_wall(b"7:45\ncall her")
    run(120)
    assert her.on_wall() == b"7:45\ncall her"
    her.focus(1)                             # a session has its own words up there
    run(120)
    assert her.on_wall() == b""
    her.focus(0)
    run(120)
    assert her.on_wall() == b"7:45\ncall her"
    her.busy(1)                              # so does what she is busy with
    run(120)
    assert her.on_wall() == b""
    her.busy(0)
    run(120)
    assert her.on_wall() == b"7:45\ncall her"
    run(11 * 60 * 1000)                      # the server has gone quiet: it may be long done
    assert her.on_wall() == b""
    her.say_wall(b"7:45\ncall her")
    run(120)
    her.say_wall(b"")
    run(120)
    assert her.on_wall() == b""


# ─── Around it ───

def test_only_the_switch_knows_of_both_looks():
    """So the old one can go one day by taking its files out: what draws the new look names nothing
    of the old, and the old names the new only where it hands over."""
    for part in [MAIN / "sandy_home.c", *MAIN.glob("sandy_home_*.[ch]")]:
        assert "sandy_face" not in part.read_text(encoding="utf-8"), part.name
    knows = {p.name for p in MAIN.glob("sandy_*.c") if "home_on()" in p.read_text(encoding="utf-8")}
    assert knows == {"sandy_home.c", "sandy_face_switch.c", "sandy_face_look.c", "sandy_face_life.c", "sandy_screen.c"}


def test_the_board_declares_the_switch_takes_it_and_says_how_it_stands():
    commands = (MAIN / "sandy_commands.c").read_text(encoding="utf-8")
    assert r'{\"id\":\"new_look\",\"kind\":\"relay\"}' in commands
    assert re.search(r'!strcmp\(out, "new_look"\)\)\s+face_set_new_look\(!strcmp\(val, "on"\)\);', commands)
    assert r',\"new_look_on\":%s' in (MAIN / "sandy_link.c").read_text(encoding="utf-8")


def test_the_tables_are_made_from_the_apps_own_file_by_the_build():
    cmake = (MAIN / "CMakeLists.txt").read_text(encoding="utf-8")
    assert "ios/SandyApp/Resources/sandy_poses.json" in cmake and "tools/home_poses.py" in cmake
    assert POSES.exists() and not list(BRAIN.glob("main/**/sandy_home_tables.inc"))


def test_the_server_draws_the_switch_for_him_and_shows_how_it_stands():
    from app.features import node_provision, node_store
    part = node_provision.PART_CATALOGUE["new_look"]
    assert part["control_type"] == "switch" and part["part_of"] == "screen" and part["label"] and part["label_en"]
    kept = node_store._clean_telemetry({"new_look_on": True, "near_on": False})
    assert node_provision.board_states(kept) == {"new_look": "on", "near": "off"}
    assert node_provision.board_states({"new_look_on": False}) == {"new_look": "off"}
    assert node_provision.board_states({}) == {}   # a board of before has no such switch

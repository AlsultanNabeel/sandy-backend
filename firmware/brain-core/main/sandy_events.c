// What happened on her, queued for the server (contract in sandy_events.h).

#include "sandy_events.h"

#include "config.h"
#include "esp_attr.h"
#include "esp_err.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include <stdio.h>
#include <string.h>
#include <time.h>
#include "freertos/FreeRTOS.h"

#include "sandy_clock.h"
#include "sandy_health.h"
// ESP-IDF 6 writes the dump only as ELF and has no format option any more: a test on
// CONFIG_ESP_COREDUMP_DATA_FORMAT_ELF here was always false, so 0.13.17 to 0.13.24 never
// read a dump and an interrupt watchdog restart came with no "crash" event.
#if CONFIG_ESP_COREDUMP_ENABLE_TO_FLASH
#include "esp_core_dump.h"
#define EVENTS_COREDUMP 1
#else
#define EVENTS_COREDUMP 0
#endif

static const char *TAG = "events";

#define EVENTS_RING 32
#define EVENT_WORD 25
// The server keeps 160 (robot_events._DETAIL_MAX): a call's end carries its playback and the
// socket's last error.
#define EVENT_DETAIL 160

typedef struct {
    int64_t up_ms;
    int64_t t;              // epoch seconds, 0 before the clock is set
    char kind[12];
    char why[EVENT_WORD];
    char detail[EVENT_DETAIL];
} event_t;

// The rows in PSRAM: internal RAM is the scarce one. Taken once at boot, before any task adds.
// Never touched under s_lock: with interrupts off on one core while the other writes flash,
// a PSRAM access stalls and the interrupt watchdog restarts her (sandy_voice_ref.c, s_ref_ring).
// Only the counters and each slot's "written" mark are, all in internal RAM: a writer takes a
// slot under the lock, fills it outside, then marks it; the reader copies the oldest marked
// one outside the lock and frees it under the lock.
static event_t *s_ring;
static bool s_written[EVENTS_RING];
static int s_head, s_count;   // s_count: slots taken, written or being written
static portMUX_TYPE s_lock = portMUX_INITIALIZER_UNLOCKED;

// Why she restarted herself, for the next boot. Its own magic: health's guard keeps its layout.
#define NOTE_MAGIC 0x45564E54u   // "EVNT"
typedef struct {
    uint32_t magic;
    char why[EVENT_WORD];
} note_t;
static RTC_NOINIT_ATTR note_t s_note;

// esp_reset_reason_t as the server's words (robot_events.RESET_REASONS, same order).
static const char *const REASONS[] = {
    "unknown", "power_on", "reset_pin", "software", "panic", "interrupt_watchdog",
    "task_watchdog", "other_watchdog", "deep_sleep", "brownout", "sdio", "usb", "jtag",
    "efuse", "power_glitch", "cpu_lockup",
};

static const char *reason_word(esp_reset_reason_t r) {
    return ((int)r >= 0 && (int)r < (int)(sizeof(REASONS) / sizeof(REASONS[0])))
               ? REASONS[r] : "unknown";
}

// Keeps [a-z0-9_] only: the server drops any other word.
static void copy_word(char *out, size_t cap, const char *in) {
    size_t k = 0;
    for (; in && *in && k + 1 < cap; in++) {
        char c = *in;
        if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
        if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_') out[k++] = c;
    }
    out[k] = '\0';
}

void events_add(const char *kind, const char *why, const char *detail) {
    if (!s_ring || !kind) return;
    event_t e = { .up_ms = esp_timer_get_time() / 1000, .t = clock_ok() ? (int64_t)time(NULL) : 0 };
    copy_word(e.kind, sizeof(e.kind), kind);
    copy_word(e.why, sizeof(e.why), why);
    if (detail) snprintf(e.detail, sizeof(e.detail), "%s", detail);
    int slot = -1;
    portENTER_CRITICAL(&s_lock);
    if (s_count < EVENTS_RING) {
        slot = (s_head + s_count) % EVENTS_RING;
        s_written[slot] = false;
        s_count++;
    }
    portEXIT_CRITICAL(&s_lock);
    const bool kept = slot >= 0;
    if (kept) {
        s_ring[slot] = e;   // the slot is this writer's until it is marked
        portENTER_CRITICAL(&s_lock);
        s_written[slot] = true;
        portEXIT_CRITICAL(&s_lock);
    }
    ESP_LOGI(TAG, "%s %s %s%s", e.kind, e.why, e.detail, kept ? "" : " (ring full, dropped)");
}

void events_note_restart(const char *why) {
    s_note.magic = NOTE_MAGIC;
    copy_word(s_note.why, sizeof(s_note.why), why);
}

#if EVENTS_COREDUMP
// The dump stays in flash, for `idf.py coredump-info` over a cable too.
// A crash with no readable dump says why there is none: ESP_ERR_NOT_FOUND (nothing was
// written), ESP_ERR_INVALID_CRC (the write stopped half way), ESP_ERR_INVALID_SIZE (it did
// not fit the partition or is not a dump).
static void add_crash(void) {
    const esp_err_t ok = esp_core_dump_image_check();
    if (ok != ESP_OK) {
        events_add("crash", "no_dump", esp_err_to_name(ok));
        return;
    }
    esp_core_dump_summary_t *s = heap_caps_calloc(1, sizeof(*s), MALLOC_CAP_SPIRAM);
    if (!s) {
        events_add("crash", "no_memory", NULL);
        return;
    }
    const esp_err_t got = esp_core_dump_get_summary(s);
    if (got != ESP_OK) {
        events_add("crash", "no_summary", esp_err_to_name(got));
    } else {
        char d[EVENT_DETAIL];
        int k = snprintf(d, sizeof(d), "%.16s pc=0x%08lx bt=", s->exc_task,
                         (unsigned long)s->exc_pc);
        for (uint32_t i = 0; i < s->exc_bt_info.depth && k > 0 && k < (int)sizeof(d) - 12; i++) {
            k += snprintf(d + k, sizeof(d) - k, "%s%08lx", i ? "," : "",
                          (unsigned long)s->exc_bt_info.bt[i]);
        }
        events_add("crash", s->exc_bt_info.corrupted ? "bt_corrupted" : "core_dump", d);
    }
    heap_caps_free(s);
}
#endif

void events_boot(void) {
    s_ring = heap_caps_calloc(EVENTS_RING, sizeof(event_t), MALLOC_CAP_SPIRAM);
    if (!s_ring) ESP_LOGE(TAG, "no memory for the event ring: events not kept");
    const esp_reset_reason_t r = esp_reset_reason();
    char detail[EVENT_DETAIL] = "";
    if (s_note.magic == NOTE_MAGIC && r == ESP_RST_SW && s_note.why[0]) {
        snprintf(detail, sizeof(detail), "she restarted: %s", s_note.why);
    }
    s_note.magic = 0;
    const char *caught = health_caught();
    if (caught && caught[0]) {
        size_t n = strlen(detail);
        snprintf(detail + n, sizeof(detail) - n, "%sstuck: %s", n ? "; " : "", caught);
    }
    events_add("boot", reason_word(r), detail);
#if EVENTS_COREDUMP
    if (r == ESP_RST_PANIC || r == ESP_RST_INT_WDT || r == ESP_RST_TASK_WDT ||
        r == ESP_RST_WDT) {
        add_crash();
    }
#endif
}

// Kind and why are already [a-z0-9_]; the detail is escaped here.
static void put_escaped(char *out, size_t cap, const char *in) {
    size_t k = 0;
    for (; *in && k + 3 < cap; in++) {
        unsigned char c = (unsigned char)*in;
        if (c < 0x20) continue;
        if (c == '"' || c == '\\') out[k++] = '\\';
        out[k++] = (char)c;
    }
    out[k] = '\0';
}

void events_flush(bool (*send)(const char *json), int max) {
    if (!s_ring || !send) return;
    for (int i = 0; i < max; i++) {
        portENTER_CRITICAL(&s_lock);
        const int slot = s_head;
        const bool ready = s_count > 0 && s_written[slot];
        portEXIT_CRITICAL(&s_lock);
        if (!ready) return;   // none, or the oldest still being written: the next flush
        const event_t e = s_ring[slot];   // only this reader frees it
        char d[2 * EVENT_DETAIL + 1];
        put_escaped(d, sizeof(d), e.detail);
        char json[512];
        int n = e.t ? snprintf(json, sizeof(json),
                               "{\"k\":\"%s\",\"why\":\"%s\",\"d\":\"%s\",\"t\":%lld,\"up\":%lld}",
                               e.kind, e.why, d, (long long)e.t, (long long)e.up_ms)
                    : snprintf(json, sizeof(json),
                               "{\"k\":\"%s\",\"why\":\"%s\",\"d\":\"%s\",\"up\":%lld}",
                               e.kind, e.why, d, (long long)e.up_ms);
        if (n > 0 && n < (int)sizeof(json) && !send(json)) return;   // kept for the next try
        portENTER_CRITICAL(&s_lock);
        s_written[slot] = false;
        s_head = (s_head + 1) % EVENTS_RING;
        s_count--;
        portEXIT_CRITICAL(&s_lock);
    }
}

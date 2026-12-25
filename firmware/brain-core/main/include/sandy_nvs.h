#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "esp_err.h"

esp_err_t nvs_sandy_init(void);

// Opens one NVS partition: encrypted on a board prepared for sale, plain on any other. Every
// store is opened here, never with nvs_flash_init() (sandy_nvs.c says why).
esp_err_t nvs_sandy_open_store(const char *partition);

// The store was erased at this boot to recover (full, or written by a newer format):
// Wi-Fi, the board's keys and every setting went with it. For the heartbeat.
bool nvs_sandy_wiped(void);

// Entries used and in all, for the heartbeat: how close the 20 KB partition is to full.
void nvs_sandy_usage(int *used, int *total);
esp_err_t nvs_load_servo_angle(uint8_t *out_angle);

// Deferred settings writes. An NVS commit disables the flash cache on both cores;
// frequent writes to this small partition triggered GC long enough to fire the
// interrupt watchdog and silently reset. Writes are coalesced per key and flushed
// after a few quiet seconds. Safe from any task.
typedef enum { NVS_VAL_U8, NVS_VAL_I32 } nvs_val_kind_t;

// `ns` matters: the neck uses "sandy", audio "sandy_audio"; the wrong one saves
// silently and reads back absent. `ns` and `key` must outlive the call (pointers are stored).
void nvs_save_deferred(const char *ns, const char *key,
                       nvs_val_kind_t kind, int32_t value);

// For shutdown paths only.
void nvs_flush_deferred(void);

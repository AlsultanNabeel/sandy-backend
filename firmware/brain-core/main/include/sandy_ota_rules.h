#pragma once
#include <stdbool.h>
#include <stdint.h>

// What an update's trial and a version number mean: pure C, no ESP-IDF, so the tests compile
// it on this machine (tests/test_firmware_ota_rules.py). sandy_ota.c does the work.

// strcmp-like, numeric per dotted part ("0.10" > "0.9"). Stops at non-digits.
int  version_cmp(const char *a, const char *b);

// Trials a release may fail before it is no longer offered, by how they ended.
typedef struct {
    uint8_t failed;      // it restarted itself, crashed, or never reached the server
    uint8_t power_cuts;  // the power went during the trial: says nothing sure about the image
} ota_strikes_t;

#define OTA_FAILED_MAX      2
// Not without end: an image that browns her out looks just like a bad supply.
#define OTA_POWER_CUTS_MAX  6

// The old image is back: one more trial ended, by a power cut or by the image itself.
void ota_strike(ota_strikes_t *s, bool power_cut);
bool ota_buried(const ota_strikes_t *s);

// One look at the trial, once a second. `held`: a call or the radio has the network, so the
// server cannot be asked and the time is not counted. `heard`: the server answered over TLS
// since this image booted.
typedef enum { TRIAL_WAIT, TRIAL_ASK, TRIAL_CONFIRM, TRIAL_NO_NETWORK, TRIAL_NO_SERVER } trial_t;
typedef struct {
    bool    call, radio;   // who has the network
    bool    connected, ever_up, heard;
    int64_t up_ms;         // connected for this long
    int64_t trial_ms;      // since boot, without the time the network was held
} trial_look_t;
typedef struct { int64_t network_ms, stable_ms, server_ms; } trial_limits_t;
trial_t ota_trial(const trial_look_t *l, const trial_limits_t *t);

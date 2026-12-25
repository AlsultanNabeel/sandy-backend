#pragma once
#include <stdbool.h>
#include <stdint.h>

// When a distance means somebody came near: pure C, no ESP-IDF, so the tests compile it on
// this machine (tests/test_firmware_range_rules.py). sandy_range.c does the measuring.

// Came within this, or has gone past that: apart, so a hand on the edge does not flicker.
#define RANGE_NEAR_CM       70
#define RANGE_FAR_CM       110
// Looks in a row that must agree. One wrong echo is ordinary; and somebody shifting in his
// chair turns the echo away for a moment without leaving.
#define RANGE_NEAR_LOOKS     3
#define RANGE_FAR_LOOKS     15
// Gone at least this long before coming near counts again: reaching over the desk and back is
// one visit.
#define RANGE_GONE_MS    30000

typedef struct {
    bool    near_now;
    bool    left_before;   // `left_ms` is set
    uint8_t near_looks, far_looks;
    int64_t left_ms;
} range_state_t;

// The echo's length as centimetres, 0 for nothing in reach (the sensor's own long pulse) and
// for a reading too short to be real.
int  range_cm(int64_t echo_us);

// One look. True once each time somebody comes near; `cm` 0 is nobody.
bool range_came_near(range_state_t *s, int cm, int64_t now_ms);

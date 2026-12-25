#include "sandy_range_rules.h"

int range_cm(int64_t echo_us) {
    // Sound there and back: 58 us a centimetre. The part is good from 2 cm to 4 m.
    const int64_t cm = echo_us / 58;
    return cm < 2 || cm > 400 ? 0 : (int)cm;
}

bool range_came_near(range_state_t *s, int cm, int64_t now_ms) {
    if (cm > 0 && cm <= RANGE_NEAR_CM) {
        s->far_looks = 0;
        if (s->near_now || ++s->near_looks < RANGE_NEAR_LOOKS) return false;
        s->near_now = true;
        s->near_looks = 0;
        return !s->left_before || now_ms - s->left_ms >= RANGE_GONE_MS;
    }
    s->near_looks = 0;
    if (cm > 0 && cm < RANGE_FAR_CM) {   // between the two: as it was
        s->far_looks = 0;
        return false;
    }
    if (s->near_now && ++s->far_looks >= RANGE_FAR_LOOKS) {
        s->near_now = false;
        s->far_looks = 0;
        s->left_before = true;
        s->left_ms = now_ms;
    }
    return false;
}

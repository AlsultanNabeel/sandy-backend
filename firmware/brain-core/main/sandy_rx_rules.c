// What the server's frames leave behind (contract in sandy_rx_rules.h).

#include "sandy_rx_rules.h"

rx_cut_t rx_cut(rx_state_t *s, const uint8_t *p, size_t len) {
    rx_cut_t c = { .body = p, .len = len };
    if (len && s->has_carry) {
        c.has_pair = true;
        c.pair[0] = s->carry;
        c.pair[1] = p[0];
        s->has_carry = false;
        c.body++;
        c.len--;
    }
    if (c.len & 1) {
        s->carry = c.body[c.len - 1];
        s->has_carry = true;
        c.len--;
    }
    return c;
}

bool rx_muted(const rx_state_t *s, int64_t now_ms) {
    return now_ms < s->muted_until_ms;
}

void rx_barge(rx_state_t *s, int64_t now_ms, int64_t mute_max_ms) {
    if (s->turn_open) s->muted_until_ms = now_ms + mute_max_ms;
    s->has_carry = false;
    s->turn_open = false;
}

void rx_interrupted(rx_state_t *s) {
    s->turn_open = false;
    s->muted_until_ms = 0;
    s->has_carry = false;
}

void rx_end_turn(rx_state_t *s) {
    s->turn_open = false;
    s->muted_until_ms = 0;
}

bool rx_new_socket(rx_state_t *s) {
    const bool listening = s->mode == CALL_LISTEN;
    rx_interrupted(s);
    s->mode = CALL_TALK;
    return listening;
}

size_t tx_stale(size_t queued, size_t held, size_t max) {
    return held || queued <= max ? 0 : queued - max;
}

bool rx_keep_while_down(bool was_open, bool his_words, bool she_talks) {
    return !was_open || (his_words && !she_talks);
}

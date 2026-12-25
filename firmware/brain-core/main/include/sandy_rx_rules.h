#pragma once
#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// What the server's frames leave behind between one and the next: the half sample of a cut
// frame, whether her reply is still coming, the mute after someone talks over her, and the
// call's mode. All of it belongs to one socket, so it is in one place and a new socket starts
// it clean. Pure C with no ESP-IDF header, so the host tests compile it as it is
// (tests/test_firmware_rx_rules.py).

// In listening mode she stays silent and the server writes down what is said; her own limits
// are the session manager's listening branch, never the talk limits (the server decides,
// these are wider).
typedef enum { CALL_TALK = 0, CALL_LISTEN } call_mode_t;

typedef struct {
    // Her reply is still coming: set by its first audio, cleared by end_turn or "interrupted".
    // While it is open an empty buffer is a gap on the network, not the end of what she says.
    volatile bool turn_open;
    // Incoming audio is dropped until then: everything before the server's answer to the
    // barge-in is the reply she was stopped in, everything after it is new.
    _Atomic int64_t muted_until_ms;
    uint8_t carry;               // a half sample split across two fragments
    volatile bool has_carry;
    volatile call_mode_t mode;   // the server's {"type":"mode","mode":...}
    _Atomic int64_t listen_since;
} rx_state_t;

// One fragment cut into whole samples: `pair` first when it is there, then `body`. A stream
// shifted by one byte plays as static.
typedef struct {
    bool has_pair;
    uint8_t pair[2];
    const uint8_t *body;
    size_t len;                  // even
} rx_cut_t;

rx_cut_t rx_cut(rx_state_t *s, const uint8_t *p, size_t len);

bool rx_muted(const rx_state_t *s, int64_t now_ms);

// Someone talks over her. Muted only while her reply is still coming: one the server already
// finished has no frame left to wait for, and the mute ate the start of her next answer.
void rx_barge(rx_state_t *s, int64_t now_ms, int64_t mute_max_ms);

void rx_interrupted(rx_state_t *s);
void rx_end_turn(rx_state_t *s);

// The call ended, or its socket is a new one: nothing of the old one is left. True when it was
// listening, which the server ended with the old socket.
bool rx_new_socket(rx_state_t *s);

// What the mics hear while the call's socket is down goes up once it is back? All of it before
// the call first opened (his question); in a call that dropped only his near words, never her
// own voice still playing.
bool rx_keep_while_down(bool was_open, bool his_words, bool she_talks);

// How many of the uplink's oldest bytes to drop, so what he says now is at most `max` behind.
// `held`: bytes still queued of the question said with the wake word. They are the oldest, so
// nothing is dropped while any wait: that would cut the start of the question first.
size_t tx_stale(size_t queued, size_t held, size_t max);

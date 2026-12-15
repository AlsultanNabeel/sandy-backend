// When she says a status line (contract in sandy_say_rules.h).

#include "sandy_say_rules.h"

#include "config.h"

bool say_rules_wanted(sandy_status_t st) {
    return st > SANDY_ST_OK && st < SANDY_ST_COUNT &&
           st != SANDY_ST_BOOTING && st != SANDY_ST_VOICE_OFF;
}

bool say_rules_speaker_free(bool call, bool wake, bool playing, bool reply_queued, bool radio) {
    return !call && !wake && !playing && !reply_queued && !radio;
}

bool say_rules_may_say(const say_rules_t *r, sandy_status_t st, int64_t shown_ms, int64_t now_ms) {
    if (!r || !say_rules_wanted(st)) return false;
    if (now_ms - shown_ms < STATUS_SAY_SETTLE_MS) return false;
    return !r->said[st] || now_ms - r->said_ms[st] >= STATUS_SAY_GAP_MS;
}

void say_rules_said(say_rules_t *r, sandy_status_t st, int64_t now_ms) {
    if (!r || st < 0 || st >= SANDY_ST_COUNT) return;
    r->said[st] = true;
    r->said_ms[st] = now_ms;
}

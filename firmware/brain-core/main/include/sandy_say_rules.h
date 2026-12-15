#pragma once
#include <stdbool.h>
#include <stdint.h>

#include "sandy_status.h"

// When she says a status line out loud (the clips, sandy_clips.h). Pure C with no ESP-IDF
// header, so the host tests compile it as it is (tests/test_firmware_status_clips.py).
// The face and the banner change at once, always; the voice is the part that can wait.

typedef struct {
    bool    said[SANDY_ST_COUNT];
    int64_t said_ms[SANDY_ST_COUNT];
} say_rules_t;

// The statuses she ever speaks: not OK (no news), not BOOTING (every normal start), not
// VOICE_OFF (the speaker itself is what failed).
bool say_rules_wanted(sandy_status_t st);

// The speaker is free for a status line: no call open or asked for by the wake word, none
// of her reply playing or waiting to, no radio on or still playing out its buffer.
bool say_rules_speaker_free(bool call, bool wake, bool playing, bool reply_queued, bool radio);

// May the shown status `st`, shown since `shown_ms`, be said at `now_ms`: one she speaks,
// standing for STATUS_SAY_SETTLE_MS (a link that flaps says nothing), and not said in the
// last STATUS_SAY_GAP_MS (config.h).
bool say_rules_may_say(const say_rules_t *r, sandy_status_t st, int64_t shown_ms, int64_t now_ms);

// She started saying `st`.
void say_rules_said(say_rules_t *r, sandy_status_t st, int64_t now_ms);

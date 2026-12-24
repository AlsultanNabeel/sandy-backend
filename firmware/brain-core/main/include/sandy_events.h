#pragma once

#include <stdbool.h>

// What happened on her, kept a few minutes on the board and sent to the server, which keeps
// it thirty days for the app's «what happened» page and her answer to «why did the radio
// stop?» (cloud/app/features/robot_events.py). Each event is a kind, a why word and a short
// detail: `boot` (reset reason), `crash` (the core dump's task and backtrace), `wake`,
// `call`, `radio`, `status` (a part's status changing), `wifi`.

// First thing at boot, after health_boot(): the ring, and the `boot` event with the reset
// reason, why she restarted herself if she did, and the crash summary after a crash.
void events_boot(void);

// One event. `kind` and `why` are short lowercase words ([a-z0-9_], up to 24); `detail`
// may be NULL. Any task, never an interrupt. Dropped when the ring is full.
void events_add(const char *kind, const char *why, const char *detail);

// Called just before a restart she chose: the word goes into the next boot's event.
// RTC memory, so it survives the restart but not a power cut.
void events_note_restart(const char *why);

// Up to `max` queued events, oldest first, each as `{"k":…,"why":…,"d":…,"t":…,"up":…}`
// handed to `send`; one that `send` refuses stays for the next try. From the control
// link's task while it is open.
void events_flush(bool (*send)(const char *json), int max);

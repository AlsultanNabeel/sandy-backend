#pragma once
#include "config.h"
#include "esp_err.h"
#include <stdbool.h>

// Real-time voice link to the cloud (/voice WebSocket): mic up, her audio down.
// Call once after Wi-Fi is up.
esp_err_t voice_init(void);

// True once the server sent auth_ok.
bool voice_is_connected(void);

// True from the wake word until idle close; others leave the face and neck alone meanwhile.
bool voice_session_is_active(void);

// Queue local PCM (24 kHz, 16-bit mono) into the cloud audio buffer, so a test beep
// proves the real output path. Returns false if the buffer is full.
bool voice_play_local_pcm(const int16_t *pcm, size_t bytes);

// Loads this board's own voice key from NVS. At boot, before the control link and in safe mode too:
// without it a signed command (`voice_verify_signed`) is checked with the shared key.
void voice_key_init(void);

// A command from the server signed like the voice hello: HMAC-SHA256 over `msg` with this
// board's own key, or the shared key while it has none. `mac_hex` is 64 hex digits.
bool voice_verify_signed(const char *msg, const char *mac_hex);
// The same HMAC itself, for a command that also carries something sealed with the key.
bool voice_key_hmac(const char *msg, unsigned char out[32]);

// The signed hello both sockets open with; `more` is what goes before its closing brace.
// Returns its length, or -1 when it does not fit (never send a cut one).
int voice_hello(char *out, size_t out_len, const char *more);
// Keeps this board's own key as the server hands it over, or forgets it (NULL). True when
// that changed anything. Any task with an internal stack (it writes flash).
bool voice_key_store(const char *hex);

// The status shown changed (sandy_status.c, any task): she says the one shown then, once
// it has settled and the speaker is free, by the rules in sandy_say_rules.h. Safe before
// voice_init; does nothing in a build without the clips.
void voice_say_status(void);

// Current speaker level 0..100, for the mouth animation.
int voice_output_level(void);

// An image is being written to flash: the echo cancelling stops (mic audio is dropped)
// until false, so the update's flash writes leave the other tasks their time. Nothing is
// lost: no call can be open while an update holds the network.
void voice_hold_for_update(bool hold);

#if SANDY_RADIO
// The server's "open" on her `radio` channel: open the radio's socket, now or after the
// call that is on. What plays, and when it ends, is the server's.
void voice_radio_open(void);
#endif

#if ENABLE_REMOTE
// Dev only: open a session as if the wake word was heard (the echo probe's /echo/wake).
void voice_dev_wake(void);
#endif

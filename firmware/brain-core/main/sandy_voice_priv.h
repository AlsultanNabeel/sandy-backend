#pragma once
// What the parts of the voice link (sandy_voice*.c) share with each other and with nobody else:
// the rest of the robot uses sandy_voice.h. Each name is defined, with its full story, in the
// part it is listed under.
// Timestamps shared across tasks and cores are _Atomic: a plain 64-bit read on this 32-bit
// core is two loads, and one torn by the other core's write is off by about 50 days.

#include "config.h"
#include "sandy_types.h"
#include "sandy_status.h"
#include "sandy_rx_rules.h"

#include <stdatomic.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "freertos/stream_buffer.h"

#include "driver/i2s_std.h"
#include "esp_afe_sr_iface.h"
#include "esp_websocket_client.h"

#if ENABLE_FACE
#include "sandy_face.h"
#endif

// Local face states: listening while open, idle after. While she speaks, the face the
// server reads from her words (a `mood` frame; happy until one comes), and after the
// reply the one `end_turn` names, held AFTER_FACE_MS before listening again.
#define AFTER_FACE_MS 2500
#if ENABLE_FACE
#define VOICE_FACE(mood) face_set_mood(mood)
// الحارس بالوش بيرجّع التعبير العابر اللي طوّل أكتر من الجلسة.
#define VOICE_SESSION(on) face_set_session_active(on)
#else
#define VOICE_FACE(mood) do {} while (0)
#define VOICE_SESSION(on) do {} while (0)
#endif

#if ENABLE_LED
#include "sandy_led.h"
#define VOICE_LED(st) led_set_state(st)
#else
#define VOICE_LED(st) do {} while (0)
#endif

// ── The session manager (sandy_voice.c) ──
int64_t now_ms(void);   // the monotonic clock
extern i2s_chan_handle_t s_rx_chan;
extern i2s_chan_handle_t s_tx_chan;
extern volatile uint32_t s_mic_overruns;
extern volatile bool s_session_active;
extern volatile bool s_wake_req;
extern _Atomic int64_t s_wake_tone_until;
#if ENABLE_SERVO
extern _Atomic int s_turn_to;
extern _Atomic int64_t s_turn_by;
#endif
extern _Atomic int64_t s_session_voice_ms;
extern int64_t s_session_open_ms;
extern _Atomic int64_t s_link_lost_ms;

// ── This board's own voice key (sandy_voice_key.c; the rest is in sandy_voice.h) ──
#define DEVKEY_HEX 64

// ── The echo reference (sandy_voice_ref.c) ──
#define REF_RING_SAMPLES   32768                 // ~2 s, a power of two
extern int16_t *s_ref_ring;
extern volatile bool s_ref_realign;
void ref_push(const int16_t *sp, int ns);
void ref_measure(int64_t mic_heard);
void ref_pair(int64_t c, int16_t *out, int n);

// ── The radio (sandy_voice_radio.c) ──
#if SANDY_RADIO
extern StreamBufferHandle_t s_radio_stream;
extern int16_t *s_radio_mix;
extern volatile bool s_radio_want;
extern volatile bool s_radio_active;
extern volatile bool s_radio_dropped;
extern _Atomic int64_t s_radio_wake_from_ms;
extern _Atomic int64_t s_radio_confirm_at;
void on_radio_frame(const char *msg, int len);
void on_radio_end(const char *msg, int len);
void radio_rx(const uint8_t *p, size_t len);
bool radio_chunk(int16_t *out, int ns);
void radio_tick(void);
#define RADIO_SOCKET() (s_radio_active)
#define RADIO_CONFIRMING() (s_radio_confirm_at != 0)
#else
#define RADIO_SOCKET() (false)
#define RADIO_CONFIRMING() (false)
#endif

// ── The server's control frames (sandy_voice_frames.c) ──
extern rx_state_t s_rx;
extern volatile bool    s_auth_refused;
extern _Atomic int64_t s_auth_refused_at;
extern volatile int32_t s_refused_backoff_ms;
extern volatile sandy_part_t   s_refused_part;
extern volatile sandy_status_t s_refused_status;
extern volatile bool s_not_paired;
extern volatile bool s_server_ended;
extern volatile sandy_melody_t s_end_melody;
extern volatile sandy_mood_t s_end_mood;
extern _Atomic int64_t s_working_since;
extern _Atomic int64_t s_last_rx_any_ms;
extern volatile bool s_call_authed;
bool json_str_field(const char *data, int len, const char *key, char *out, size_t cap);
void on_ws_text(const char *msg, int len);

// ── The socket (sandy_voice_ws.c) ──
#define RX_TEXT_MAX 2048
extern esp_websocket_client_handle_t s_client;
extern SemaphoreHandle_t s_ws_mutex;
extern volatile bool s_authed;
extern _Atomic int64_t s_last_rx_audio_ms;
extern int64_t s_rx_piece_ms;
extern volatile int32_t s_call_wait_max_ms;
extern volatile bool s_server_closed;
extern _Atomic bool s_drop_due;
extern char *s_rx_text;
void ws_err_take(char *out, size_t cap);
bool ws_open(void);
void ws_close(void);

// ── The uplink (sandy_voice_tx.c) ──
// 128 KB PSRAM ≈ 4 s of uplink audio before drops (link stalls ~1 s here).
#define TX_STREAM_BYTES        (128 * 1024)
// After the longest a send can take: its wait for the TLS turn (TURN_WAIT_MAX_MS, 12 s,
// sandy_ws_tls.c) and then its own write (TX_SEND_TIMEOUT_MS).
#define TX_STUCK_MS  30000
extern StreamBufferHandle_t s_tx_stream;
extern volatile uint32_t s_tx_drop_bytes;
extern _Atomic uint32_t s_tx_protected;
extern volatile bool s_barge_pending;
extern volatile bool s_listen_end_pending;
extern _Atomic int64_t s_tx_send_since;
bool mic_send(const void *pcm, size_t bytes);   // false: dropped, not queued
void tx_stream_drain(void);
void ws_tx_task(void *arg);

// ── The speaker (sandy_voice_spk.c) ──
#define SPK_CHUNK_BYTES     1920    // ~40 ms at 24 kHz / 16-bit
extern StreamBufferHandle_t s_spk_stream;
extern SemaphoreHandle_t s_spk_wr_lock;
extern volatile bool s_playing;
extern volatile uint32_t s_spk_rx_bytes;
extern volatile uint32_t s_spk_drop_bytes;
extern volatile bool s_spk_flush;
extern volatile sandy_mood_t s_talk_mood;
extern volatile sandy_mood_t s_after_mood;
extern _Atomic int64_t s_after_until_ms;
extern volatile int32_t s_played_ms;
extern int    s_calm_replies;
extern int16_t *s_say_buf;
const uint8_t *clips_pack(size_t *len);
void call_play_start(void);
void call_play_report(char *out, size_t cap);
void spk_task(void *arg);

// ── The mics and the audio front end (sandy_voice_mic.c) ──
extern const esp_afe_sr_iface_t *s_afe;
extern esp_afe_sr_data_t *s_afe_data;
extern bool s_wake_ready;
#define MIC_Q_BYTES (VOICE_IN_RATE / 2 * 3 * sizeof(int16_t))   // half a second
extern StreamBufferHandle_t s_mic_q;
#if ENABLE_SERVO
extern volatile int s_ear_l, s_ear_r;
#endif
bool afe_init(void);
void feed_task(void *arg);
void mic_task(void *arg);

// ── What the front end hears: the wake word, his speech, the barge-in (sandy_voice_hear.c) ──
#define PREROLL_BYTES   (128 * 1024)  // 4 s at 16 kHz / 16-bit
extern StreamBufferHandle_t s_preroll;
extern volatile bool s_preroll_due;
extern _Atomic int64_t s_tx_open_until;
void proc_task(void *arg);

// The speaker: spk_task plays her voice (its cushion grows and shrinks with the link), her spoken
// status lines and the radio, and gives every sample the amp took to the echo reference.

#include "sandy_voice.h"
#include "sandy_voice_priv.h"
#include "sandy_audio_ctl.h"
#include "sandy_clips.h"
#include "sandy_health.h"
#include "sandy_say_rules.h"
#include "sandy_wifi.h"

#include "esp_log.h"

static const char *TAG = "voice";

StreamBufferHandle_t s_spk_stream;   // server audio waiting to play

volatile bool s_playing;              // true only while actively playing audio
static volatile int  s_out_level;            // 0..100, what the amp plays now (lip sync)

// Playback counters since boot: dropped > 0 = jitter overflow, gaps = mid-reply dropouts.
volatile uint32_t s_spk_rx_bytes;     // audio received from the cloud
volatile uint32_t s_spk_drop_bytes;   // received but didn't fit the buffer
static uint32_t s_spk_play_bytes;            // actually written to the amp
static int s_spk_gaps;                       // playback restarts within 2s
// This call's playback, for the event that ends it (call_play_report): the counters as the
// call opened and the largest cushion it reached.
static int      s_call_gaps0;
static uint32_t s_call_drop0;
static size_t   s_call_cushion_max;

// Barge-in: the buffer is dumped.
volatile bool s_spk_flush;

// Her face for this reply, and the one to hold once it has played (MOOD_COUNT: none).
volatile sandy_mood_t s_talk_mood = MOOD_HAPPY;
volatile sandy_mood_t s_after_mood = MOOD_COUNT;
_Atomic int64_t s_after_until_ms;   // 0: not holding an after-reply face

// Two writers (websocket, local sounds); a stream buffer allows one at a time.
SemaphoreHandle_t s_spk_wr_lock;

// The amp takes 40 ms chunks into ~60 ms of DMA: a write this late means it is wedged.
#define SPK_WRITE_TIMEOUT_MS       500
#define SPK_FAILS_BEFORE_RESTART   3

// Only the amp's own fault is cleared by its recovery.
static volatile bool s_spk_fault;

// Adaptive jitter buffer: starts short, grows a step on every audible gap, shrinks
// after a run of clean replies. 24 kHz 16-bit = 48000 B/s: 120 ms min, 480 ms max, 90 ms steps.
#define SPK_PREBUF_MIN      5760
#define SPK_PREBUF_MAX      23040
#define SPK_PREBUF_STEP     4320
// النزول أبطأ من الطلوع بقصد: التقطيع أسوأ من التأخير.
#define SPK_CALM_REPLIES    4

// The first call starts at 300 ms (on this Wi-Fi the first reply grew it there anyway).
static size_t s_prebuf = SPK_PREBUF_MIN + 2 * SPK_PREBUF_STEP;
// Her audio played in this call, in ms: the echo cancelling has learned the room only after
// a few seconds of it, so no voice stops her before VOICE_BARGE_AFTER_MS.
volatile int32_t s_played_ms;
int    s_calm_replies;
// 3>>3 = 0.375 of full scale.
#define SPK_VOL_MUL         3
#define SPK_VOL_SHIFT       3

// Hands one chunk to the amp and records what it took as the reference. Returns the bytes
// it took (fewer than n: the amp did not take all of it in time).
static size_t spk_write(int16_t *buf, size_t n, int *spk_fails) {
    size_t written = 0;
    esp_err_t wr = i2s_channel_write(s_tx_chan, buf, n, &written,
                                     pdMS_TO_TICKS(SPK_WRITE_TIMEOUT_MS));
    if (written) ref_push(buf, (int)(written / sizeof(int16_t)));
    if (wr == ESP_OK && written == n) {
        if (*spk_fails) {
            *spk_fails = 0;
            if (s_spk_fault) {
                s_spk_fault = false;
                status_set(SANDY_PART_VOICE, SANDY_ST_OK);
            }
        }
        return written;
    }
    if (++*spk_fails % SPK_FAILS_BEFORE_RESTART == 0) {
        // The rest of this chunk is lost; a wedged amp channel gets restarted.
        i2s_channel_disable(s_tx_chan);
        esp_err_t en = i2s_channel_enable(s_tx_chan);
        ESP_LOGW(TAG, "speaker write failed (%s, %u of %u bytes) — restarted (%s)",
                 esp_err_to_name(wr), (unsigned)written, (unsigned)n, esp_err_to_name(en));
        if (*spk_fails == SPK_FAILS_BEFORE_RESTART * 2 && !s_spk_fault) {
            s_spk_fault = true;
            status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
        }
    }
    return written;
}

// A reply's audio stopping this long is its end (shorter gaps keep the cushion)...
#define SPK_DRY_END_MS       300
// ...unless the server has not said end_turn yet: then it is a gap on the network, and she
// waits this long for the rest, still talking, before taking it as the end.
#define SPK_TURN_GAP_MAX_MS  3000

// spk_task, once a reply has played out: her after face for a moment, else listening.
static void spk_reply_done(void) {
    s_playing = false;
    s_out_level = 0;
    if (s_session_active) {
        if (s_after_mood < MOOD_COUNT) {
            VOICE_FACE(s_after_mood);
            s_after_until_ms = now_ms() + AFTER_FACE_MS;
        } else {
            VOICE_FACE(MOOD_FOCUSED);
        }
        VOICE_LED(LED_STATE_LISTENING);
    }
    s_after_mood = MOOD_COUNT;
    s_talk_mood = MOOD_HAPPY;
    // Per-reply health: rx≈played, dropped=0, gaps=0 is clean.
    ESP_LOGI(TAG, "playback report: rx=%u played=%u dropped=%u gaps=%d",
             (unsigned)s_spk_rx_bytes, (unsigned)s_spk_play_bytes,
             (unsigned)s_spk_drop_bytes, s_spk_gaps);
}

static int16_t s_silence[SPK_CHUNK_BYTES / sizeof(int16_t)];

// Nothing of hers to play: the radio if there is any, else silence, so the amp never stops.
static void spk_quiet(int *spk_fails) {
#if SANDY_RADIO
    const int ns = SPK_CHUNK_BYTES / (int)sizeof(int16_t);
    if (s_radio_mix && radio_chunk(s_radio_mix, ns)) {
        for (int i = 0; i < ns; i++) s_radio_mix[i] = spk_apply(s_radio_mix[i]);
        spk_write(s_radio_mix, SPK_CHUNK_BYTES, spk_fails);
        return;
    }
#endif
    spk_write(s_silence, sizeof(s_silence), spk_fails);
}

// ─── Her spoken status lines ───
// The pack is in the app image (main/CMakeLists.txt embeds main/clips/status_clips.bin when
// it exists), so it ships with every signed update and always matches this table. A build
// without it says nothing: the face and the banner carry each status alone.
#ifndef SANDY_STATUS_CLIPS
#define SANDY_STATUS_CLIPS 0
#endif
#if SANDY_STATUS_CLIPS
extern const uint8_t s_clips_start[] asm("_binary_status_clips_bin_start");
extern const uint8_t s_clips_end[] asm("_binary_status_clips_bin_end");
#endif

const uint8_t *clips_pack(size_t *len) {
#if SANDY_STATUS_CLIPS
    *len = (size_t)(s_clips_end - s_clips_start);
    return s_clips_start;
#else
    *len = 0;
    return NULL;
#endif
}

// The shown status changed (any task, an event handler too): when it did, and that there is
// something to say. spk_task decides what and when.
static volatile bool s_say_pending;
static _Atomic int64_t s_say_shown_ms;
// spk_task's own.
static say_rules_t s_say_rules;
static clip_player_t s_say_clip;
static bool s_say_on;          // a line is being said
int16_t *s_say_buf;     // one chunk (PSRAM); NULL: no pack in this build, never speaks

void voice_say_status(void) {
    s_say_shown_ms = now_ms();
    s_say_pending = true;
}

// spk_task, where silence would go: the next chunk of a status line, if one is due and the
// speaker is free. False: nothing said, play silence (or the radio).
static bool say_chunk(int *spk_fails) {
    if (!s_say_buf) return false;
    bool radio = false;
#if SANDY_RADIO
    // A closed radio's buffer plays on, low, until it is empty.
    radio = s_radio_active || (s_radio_stream && xStreamBufferBytesAvailable(s_radio_stream));
#endif
    const bool wake = s_wake_req;
    if (!say_rules_speaker_free(s_session_active, wake, s_playing,
                                xStreamBufferBytesAvailable(s_spk_stream) > 0, radio)) {
        // A call or the radio takes the speaker: the line stops where it is and is not
        // started again (it counts as said), so she never talks over him.
        s_say_on = false;
        return false;
    }
    if (!s_say_on) {
        if (!s_say_pending) return false;
        const int64_t now = now_ms();
        if (now - s_say_shown_ms < STATUS_SAY_SETTLE_MS) return false;   // settling: ask again
        s_say_pending = false;
        // The status shown now, not the one that asked: one that already cleared is not news.
        const sandy_status_t st = status_get();
        if (!say_rules_may_say(&s_say_rules, st, s_say_shown_ms, now)) return false;
        size_t len;
        const uint8_t *pack = clips_pack(&len);
        if (!clip_open(pack, len, status_id(st), &s_say_clip)) {
            ESP_LOGW(TAG, "no status clip for %s: shown, not said", status_id(st));
            return false;
        }
        say_rules_said(&s_say_rules, st, now);
        s_say_on = true;
        ESP_LOGI(TAG, "saying status %s", status_id(st));
    }
    const int ns = SPK_CHUNK_BYTES / (int)sizeof(int16_t);
    const int n = clip_next(&s_say_clip, s_say_buf, ns);
    if (n == 0) {
        s_say_on = false;
        return false;
    }
    // The volume he set, as for her replies; the amp's reference sees what it plays.
    for (int i = 0; i < n; i++) s_say_buf[i] = spk_apply(s_say_buf[i]);
    for (int i = n; i < ns; i++) s_say_buf[i] = 0;
    spk_write(s_say_buf, SPK_CHUNK_BYTES, spk_fails);
    return true;
}

// Drain server audio into the speaker; silence when there's nothing to play, so the amp's
// clock and the echo reference never stop.
void spk_task(void *arg) {
    uint8_t buf[SPK_CHUNK_BYTES];
    bool playing = false;     // the amp is taking her audio now
    bool paused = false;      // ran dry with her turn still open: still talking, re-cushioning
    int64_t first_seen = 0;   // when data first appeared while idle
    int64_t last_stop = 0;    // when playback last went idle
    int64_t dry_since = 0;    // playing, but nothing arrived since then
    int spk_fails = 0;        // amp writes in a row that did not finish
    health_watch();
    for (;;) {
        health_feed();
        // Barge-in: dump the buffer; the DMA tail plays out, then silence.
        if (s_spk_flush) {
            s_spk_flush = false;
            while (xStreamBufferReceive(s_spk_stream, buf, sizeof(buf), 0) > 0) {}
            playing = false;
            paused = false;
            s_playing = false;
            first_seen = 0;
            last_stop = now_ms();
            if (s_session_active) {
                VOICE_FACE(MOOD_FOCUSED);
                VOICE_LED(LED_STATE_LISTENING);
            }
        }
        if (!playing) {
            size_t avail = xStreamBufferBytesAvailable(s_spk_stream);
            if (avail == 0) {
                first_seen = 0;
                if (paused) {
                    // The rest of the reply is late: wait while the turn is open, up to the cap.
                    if (!s_rx.turn_open || now_ms() - dry_since >= SPK_TURN_GAP_MAX_MS) {
                        paused = false;
                        spk_reply_done();
                    }
                } else {
                    s_playing = false;
                    // The after-reply face has been held long enough: back to listening.
                    if (s_after_until_ms && now_ms() >= s_after_until_ms) {
                        s_after_until_ms = 0;
                        if (s_session_active) VOICE_FACE(MOOD_FOCUSED);
                    }
                }
            } else if (first_seen == 0) {
                first_seen = now_ms();
            }
            // Start once cushioned, or after 250 ms so a short reply never sticks (half-duplex would stay muted).
            if (avail && (avail >= s_prebuf || (now_ms() - first_seen) > 250)) {
                playing = true;
                s_playing = true;
                dry_since = 0;
                if (!paused) {
                    s_after_until_ms = 0;
                    VOICE_FACE(s_talk_mood);    // talking face
                    VOICE_LED(LED_STATE_TALKING);
                }
                paused = false;
                // Restart right after a stop = audible mid-reply gap.
                if (last_stop && (now_ms() - last_stop) < 2000) {
                    s_spk_gaps++;
                    // انقطعت بنص الرد: بنكبّر المخزن فورًا.
                    s_calm_replies = 0;
                    if (s_prebuf < SPK_PREBUF_MAX) {
                        s_prebuf += SPK_PREBUF_STEP;
                        if (s_prebuf > SPK_PREBUF_MAX) s_prebuf = SPK_PREBUF_MAX;
                        if (s_prebuf > s_call_cushion_max) s_call_cushion_max = s_prebuf;
                        ESP_LOGI(TAG, "jitter buffer up to %u ms",
                                 (unsigned)(s_prebuf / 48));
                    }
                } else if (s_prebuf > SPK_PREBUF_MIN
                           && ++s_calm_replies >= SPK_CALM_REPLIES) {
                    s_calm_replies = 0;
                    s_prebuf -= SPK_PREBUF_STEP;
                    if (s_prebuf < SPK_PREBUF_MIN) s_prebuf = SPK_PREBUF_MIN;
                    ESP_LOGI(TAG, "jitter buffer down to %u ms",
                             (unsigned)(s_prebuf / 48));
                }
            } else {
                // Nothing of hers: a status line, else silence (or the radio), which paces this loop.
                if (!say_chunk(&spk_fails)) spk_quiet(&spk_fails);
                continue;
            }
        }
        // Never wait here: a pause in the writes is a pause on the amp the reference never saw.
        size_t n = xStreamBufferReceive(s_spk_stream, buf, sizeof(buf), 0) & ~(size_t)1;
        if (n) {
            dry_since = 0;
            int16_t *s = (int16_t *)buf;
            for (int i = 0; i < (int)(n / sizeof(int16_t)); i++) {
                s[i] = (int16_t)(((int32_t)s[i] * SPK_VOL_MUL) >> SPK_VOL_SHIFT);
            }
            // Runtime volume BEFORE the reference is taken, so the AEC sees what the amp plays.
            {
                int16_t *v = (int16_t *)buf;
                int64_t sum = 0;
                const int ns = (int)(n / sizeof(int16_t));
#if SANDY_RADIO
                // The radio under her voice; the mouth's level is hers alone.
                const bool radio = s_radio_mix && radio_chunk(s_radio_mix, ns);
#endif
                for (int i = 0; i < ns; i++) {
                    v[i] = spk_apply(v[i]);
                    sum += v[i] < 0 ? -v[i] : v[i];
#if SANDY_RADIO
                    if (radio) {
                        const int32_t m = (int32_t)v[i] + spk_apply(s_radio_mix[i]);
                        v[i] = (int16_t)(m > 32767 ? 32767 : m < -32768 ? -32768 : m);
                    }
#endif
                }
                // Mean level of these 40 ms, for the mouth.
                int lvl = ns ? (int)(sum / ns) / 30 : 0;
                s_out_level = lvl > 100 ? 100 : lvl;
            }
            const size_t took = spk_write((int16_t *)buf, n, &spk_fails);
            s_spk_play_bytes += took;
            s_played_ms += (int32_t)(took / (VOICE_OUT_RATE * 2 / 1000));
            continue;
        }
        // Dry: meanwhile silence, and after SPK_DRY_END_MS the amp stops taking her audio.
        if (!dry_since) dry_since = now_ms();
        s_out_level = 0;
        if (now_ms() - dry_since < SPK_DRY_END_MS) {
            spk_quiet(&spk_fails);
            continue;
        }
        playing = false;
        first_seen = 0;
        last_stop = now_ms();
        if (s_rx.turn_open) {
            paused = true;    // a gap: the cushion fills again before she goes on
            continue;
        }
        spk_reply_done();
    }
}

bool voice_play_local_pcm(const int16_t *pcm, size_t bytes) {
    // Same buffer as the cloud voice, so a local sound proves the real path.
    if (!s_spk_stream || !s_spk_wr_lock || !pcm || bytes == 0) return false;
    if (xSemaphoreTake(s_spk_wr_lock, pdMS_TO_TICKS(200)) != pdTRUE) return false;
    bool ok = xStreamBufferSpacesAvailable(s_spk_stream) >= bytes &&
              xStreamBufferSend(s_spk_stream, pcm, bytes, 0) == bytes;
    xSemaphoreGive(s_spk_wr_lock);
    return ok;
}

// A call opens: its playback is counted from here (call_play_report).
void call_play_start(void) {
    s_call_gaps0 = s_spk_gaps;
    s_call_drop0 = s_spk_drop_bytes;
    s_call_cushion_max = s_prebuf;
    s_call_wait_max_ms = 0;
    s_rx_piece_ms = 0;
}

// What the call's playback was, for the event that ends it (23 Dec 2026: her sound came choppy
// with the server sending it with no error, and these numbers were only on the cable).
// "gaps": her audio stopped and started again inside a reply; "lost": bytes of hers that did not
// fit the buffer; "wait": the longest ms between two pieces of one reply; "cushion": the most
// ms the buffer filled before playing; "rssi": the Wi-Fi's signal as the call ends.
void call_play_report(char *out, size_t cap) {
    snprintf(out, cap, "gaps %d lost %u wait %d cushion %u rssi %d",
             s_spk_gaps - s_call_gaps0, (unsigned)(s_spk_drop_bytes - s_call_drop0),
             (int)s_call_wait_max_ms, (unsigned)(s_call_cushion_max / (VOICE_OUT_RATE * 2 / 1000)),
             wifi_sandy_rssi());
}

int voice_output_level(void) {
    return s_playing ? s_out_level : 0;
}

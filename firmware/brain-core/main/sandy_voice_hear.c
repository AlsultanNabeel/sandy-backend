// What she hears, from the front end: proc_task finds the wake word, his speech and a voice over
// hers, opens the call, sends the speech up and stops her when he talks.

#include "sandy_voice_priv.h"
#include "sandy_echo_probe.h"
#include "sandy_events.h"
#include "sandy_health.h"

#include <stdlib.h>

#include "freertos/task.h"

#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_wn_iface.h"

#if ENABLE_BUZZER
#include "sandy_buzzer.h"
#endif

static const char *TAG = "voice";

// Safety cap only: a server that never answers the barge-in does not mute her for good.
#define SPK_SQUELCH_MAX_MS  5000

// Send the preroll as soon as auth_ok arrives, not on the next loud frame.
volatile bool s_preroll_due;

// Pre-roll: audio between wake word and auth_ok (~1.2 s handshake), sent first.
// When full, the OLDEST audio is kept (the question).
StreamBufferHandle_t s_preroll;

// ── Uplink: speech, not the room ──
// The front end says when it is speech; a hangover keeps trailing words and lets the
// server see the quiet that ends the turn.
#define TX_HANGOVER_MS      900

_Atomic int64_t s_tx_open_until;   // proc_task reads, the session manager clears

// proc_task, its only reader and writer: the held audio dropped, read empty rather than reset
// (sandy_psram.h).
static void preroll_drop(void) {
    if (!s_preroll) return;
    uint8_t tmp[512];
    while (xStreamBufferReceive(s_preroll, tmp, sizeof(tmp), 0) > 0) {}
}

// Send audio captured while connecting before the live frame.
static void preroll_flush(void) {
    if (!s_preroll) return;
    uint8_t tmp[1024];
    size_t n, total = 0;
    while ((n = xStreamBufferReceive(s_preroll, tmp, sizeof(tmp), 0)) > 0) {
        mic_send(tmp, n);
        s_tx_protected += (uint32_t)n;   // the catch-up rule leaves these alone
        total += n;
    }
    if (total) ESP_LOGI(TAG, "sent %u ms of held audio first", (unsigned)(total / 32));
}

// Someone talks over her: silence her here at once (no round trip), and tell the server.
static void barge_in(const char *why) {
    ESP_LOGI(TAG, "barge-in: %s", why);
    rx_barge(&s_rx, now_ms(), SPK_SQUELCH_MAX_MS);   // muted until "interrupted" or end_turn
    s_spk_flush = true;
    // End the half-duplex tail now, but keep it a time: zero sent the no-reply check back to
    // the call's opening, so stopping her after ninety seconds hung the call up.
    s_last_rx_audio_ms = now_ms() - VOICE_HALF_DUPLEX_TAIL_MS;
    s_session_voice_ms = now_ms();
    s_barge_pending = true;
}

// The front end works at full headroom; this fixed gain (saturating) brings its output
// to the level the thresholds and the server expect. Returns the mean level.
static int apply_gain(const int16_t *in, int16_t *out, int n) {
    int64_t sum_abs = 0;
    for (int i = 0; i < n; i++) {
        int32_t v = (int32_t)in[i] << (16 - VOICE_MIC_GAIN_SHIFT);
        if (v > 32767) v = 32767;
        else if (v < -32768) v = -32768;
        out[i] = (int16_t)v;
        sum_abs += (v < 0) ? -v : v;
    }
    return (int)(sum_abs / (n ? n : 1));
}

// The bar his speech must clear: VOICE_NEAR_PCT of how loud he is, between VOICE_NEAR_MIN
// and VOICE_NEAR_MAX (a loud close wake word left his normal voice under it all call).
static int near_bar(int caller_level) {
    int bar = caller_level * VOICE_NEAR_PCT / 100;
    if (bar < VOICE_NEAR_MIN) bar = VOICE_NEAR_MIN;
    if (bar > VOICE_NEAR_MAX) bar = VOICE_NEAR_MAX;
    return bar;
}

// Reads the front end: one clean voice, whether it is speech, and the wake word. Opens
// the session on the wake word, sends speech up, and while she talks a voice over her
// (her own echo is already removed here) stops her at once.
void proc_task(void *arg) {
    const int chunk = s_afe->get_fetch_chunksize(s_afe_data);
    int16_t *out = malloc((size_t)chunk * sizeof(int16_t));
    if (!out) {
        ESP_LOGE(TAG, "voice buffer alloc failed");
        status_set(SANDY_PART_VOICE, SANDY_ST_LOW_MEMORY);
        vTaskDelete(NULL);
        return;
    }
    int64_t last_diag = 0;
    int speech_ms = 0;   // near speech over her playing, unbroken so far
    // The last ~1.5 s of levels: the wake word's loudness is taken from it.
    enum { LEVEL_SLOTS = 48 };
    int levels[LEVEL_SLOTS] = {0};
    int level_at = 0;
    int caller_level = 0;              // how loud the caller is (wake word, then their speech)
    int near_level = VOICE_NEAR_MIN;   // VOICE_NEAR_PCT of it
    bool was_talking = false;          // she was talking on the last chunk
#if SANDY_RADIO
    int confirm_ms = 0;                // his speech since a wake word over the radio
    int radio_turn = -1;               // the neck's angle, kept until his words come
#endif

    health_watch();
    for (;;) {
        health_feed();
        // Returns within 2 s even with no audio.
        afe_fetch_result_t *res = s_afe->fetch(s_afe_data);
        if (!res || res->ret_value == ESP_FAIL || !res->data || res->data_size <= 0) {
            // A failing fetch returns at once: yield, or this spins on Wi-Fi's core.
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }
        int frames = res->data_size / (int)sizeof(int16_t);
        if (frames > chunk) frames = chunk;
        bool wake = res->wakeup_state == WAKENET_DETECTED;
#if SANDY_RADIO
        if (wake && !s_session_active && now_ms() < s_radio_wake_from_ms) {
            // The radio's socket is connecting or just up: what woke her is the handshake, not
            // him (RADIO_WAKE_AFTER_MS). It does not set his loudness either.
            ESP_LOGI(TAG, "wake word ignored: the radio is still connecting");
            wake = false;
        }
#endif
        int avg = apply_gain(res->data, out, frames);
        levels[level_at] = avg;
        level_at = (level_at + 1) % LEVEL_SLOTS;
        if (wake) {
            // How loud the caller is, from the wake word they just said.
            int peak = 0;
            for (int i = 0; i < LEVEL_SLOTS; i++) if (levels[i] > peak) peak = levels[i];
            caller_level = peak;
            near_level = near_bar(caller_level);
            ESP_LOGI(TAG, "wake level %d -> near bar %d (channel %d)", peak, near_level,
                     res->trigger_channel_id);
        }
        // Speech, and from the caller: another room's voices stay below the bar.
        const bool vad = res->vad_state == VAD_SPEECH;
        // Listening, the other side of his conversation counts too: a lower bar (the TV
        // across the room stays under it; the server's own far filter is lower as well).
        const int heard_level = s_rx.mode == CALL_LISTEN
                                    ? near_level * VOICE_LISTEN_NEAR_PCT / 100 : near_level;
        const bool speech = vad && avg >= heard_level;
        if (speech && caller_level) {
            // Follow the caller as they move: only their own speech (above the bar) moves it.
            caller_level = (caller_level * 15 + avg) / 16;
            near_level = near_bar(caller_level);
        }
        // Only over her audible playing, and only unbroken: a chunk under the bar starts it
        // again. Counted from before her reply, or across gaps, it stopped her as soon as she
        // began (her own echo and the Wi-Fi's rumble pass the bar in short bursts, 256 ms at
        // most in the probe's recordings).
        // Over her, the bar is the caller's own loudness, not a share of it: what is left of
        // her echo sits well under it, a person talking over her does not.
        int barge_level = caller_level * VOICE_BARGE_PCT / 100;
        if (barge_level < near_level) barge_level = near_level;
        if (vad && avg >= barge_level && s_playing && s_played_ms >= VOICE_BARGE_AFTER_MS) {
            speech_ms += frames * 1000 / VOICE_IN_RATE;
        } else {
            speech_ms = 0;
        }
        const size_t bytes = (size_t)frames * sizeof(int16_t);
        bool sandy_talking = s_playing ||
                             (now_ms() - s_last_rx_audio_ms) < VOICE_HALF_DUPLEX_TAIL_MS;
        const bool probe_talking = sandy_talking;
        bool barged = false;

        if (!s_session_active) {
            // Woken, the call not open yet (freeing memory, waiting out an update check, the
            // socket): keep what is said, or the start of the question is lost.
            if ((s_wake_req || RADIO_CONFIRMING()) && s_preroll) xStreamBufferSend(s_preroll, out, bytes, 0);
            if (wake) {
                ESP_LOGI(TAG, "wake word detected");
                // Over a radio that plays, the song itself may have woken her: it goes silent,
                // still open, and only his words ask for the call (RADIO_WAKE_CONFIRM_MS).
#if SANDY_RADIO
                const bool over_radio =
                    RADIO_SOCKET() && s_authed && now_ms() >= s_radio_wake_from_ms;
                if (over_radio) {
                    s_radio_confirm_at = now_ms();
                    confirm_ms = 0;
                    radio_turn = -1;
                    ESP_LOGI(TAG, "wake word over the radio: it goes quiet, waiting for his words");
                }
#else
                const bool over_radio = false;
#endif
                preroll_drop();  // fresh capture
                // Local "heard you" cue, independent of the network.
#if ENABLE_BUZZER
                s_wake_tone_until = now_ms() + VOICE_WAKE_TONE_MS;
                buzzer_play(MELODY_CURIOUS);
#endif
#if ENABLE_FACE
                face_set_mood(MOOD_CURIOUS);
#endif
#if ENABLE_SERVO
                // Turn toward the caller: ±10% L/R imbalance already means full swing.
                int tot = s_ear_l + s_ear_r;
                if (tot > 0) {
                    int bal = ((s_ear_r - s_ear_l) * 100) / tot;   // -100 .. +100
                    if (VOICE_EARS_INVERT) bal = -bal;
                    int off = bal * VOICE_EARS_SWING / 10;
                    if (off >  VOICE_EARS_SWING) off =  VOICE_EARS_SWING;
                    if (off < -VOICE_EARS_SWING) off = -VOICE_EARS_SWING;
#if SANDY_RADIO
                    if (over_radio) radio_turn = 90 + off;   // turns once he speaks
#endif
                    if (!over_radio) {
                        s_turn_by = now_ms() + VOICE_TURN_LATEST_MS;
                        s_turn_to = 90 + off;
                    }
                    ESP_LOGI(TAG, "ears: l=%d r=%d bal=%d -> angle=%d",
                             s_ear_l, s_ear_r, bal, 90 + off);
                }
#endif
                events_add("wake", over_radio ? "over_radio" : "heard", NULL);
                if (!over_radio) s_wake_req = true;   // last: the session manager acts on it at once
            }
#if SANDY_RADIO
            if (s_wake_req) s_radio_confirm_at = 0;   // a call asked for some other way
            if (s_radio_confirm_at && !s_wake_req) {
                const int64_t since = now_ms() - s_radio_confirm_at;
                if (since >= RADIO_CONFIRM_SETTLE_MS && vad && avg >= VOICE_NEAR_MIN) {
                    confirm_ms += frames * 1000 / VOICE_IN_RATE;
                }
                if (confirm_ms >= RADIO_CONFIRM_SPEECH_MS) {
                    // His words: the call opens as always, the radio closes for it.
                    ESP_LOGI(TAG, "his words after the wake word: the call opens");
                    events_add("wake", "radio_words", NULL);
                    s_radio_confirm_at = 0;
#if ENABLE_SERVO
                    if (radio_turn >= 0) {
                        s_turn_by = now_ms() + VOICE_TURN_LATEST_MS;
                        s_turn_to = radio_turn;
                    }
#endif
                    s_wake_req = true;
                } else if (since >= RADIO_WAKE_CONFIRM_MS) {
                    // Nothing from him: it was the song. The radio comes back up where it is.
                    ESP_LOGI(TAG, "no words after the wake word: the radio plays on");
                    events_add("wake", "radio_song", NULL);
                    s_radio_confirm_at = 0;
                    preroll_drop();
                    VOICE_FACE(MOOD_IDLE);
                }
            }
#endif
        } else {
            if (wake && sandy_talking) {
#if ENABLE_BUZZER
                buzzer_play(MELODY_CURIOUS);
#endif
                barge_in("wake word");
                barged = true;
                sandy_talking = false;
            }
            if (wake && s_rx.mode == CALL_LISTEN && !sandy_talking) {
                // Her name while she listens: he is done.
#if ENABLE_BUZZER
                buzzer_play(MELODY_YES);
#endif
                s_listen_end_pending = true;
            }
            // Speech or her own audio keeps the session alive.
            if (speech || sandy_talking) s_session_voice_ms = now_ms();
            if (s_authed && s_preroll_due) {
                // auth_ok just arrived: send the preroll now.
                s_preroll_due = false;
                preroll_flush();
            }
            // She stopped with speech held that never became a barge-in: it was said over
            // her, so it must not go up as the start of the next thing said.
            if (s_authed && was_talking && !sandy_talking && !barged && s_preroll) {
                preroll_drop();
            }
            was_talking = sandy_talking;
            if (!s_authed) {
                // Connecting or reconnecting: kept, and flushed once authed.
                if (speech && !sandy_talking) s_tx_open_until = now_ms() + TX_HANGOVER_MS;
                if (s_preroll && rx_keep_while_down(s_call_authed, now_ms() < s_tx_open_until,
                                                    sandy_talking)) {
                    xStreamBufferSend(s_preroll, out, bytes, 0);
                }
            } else if (sandy_talking) {
                // Held until it is clearly a person (VOICE_BARGE_MS), then she stops here and
                // what was held goes up first, so the start of the interruption isn't lost.
                if (!speech) {
                    preroll_drop();
                } else {
                    if (s_preroll) xStreamBufferSend(s_preroll, out, bytes, 0);
                    if (speech_ms >= VOICE_BARGE_MS) {
                        barge_in("voice");
                        barged = true;
                        preroll_flush();
                        s_tx_open_until = now_ms() + TX_HANGOVER_MS;
                    }
                }
            } else if (speech || now_ms() < s_tx_open_until) {
                if (speech && now_ms() >= s_tx_open_until && res->vad_cache_size > 0) {
                    // The start of the word the detector needed before it was sure.
                    const int16_t *cache = res->vad_cache;
                    int left = res->vad_cache_size / (int)sizeof(int16_t);
                    while (left > 0) {
                        int n = left < chunk ? left : chunk;
                        apply_gain(cache, out, n);
                        mic_send(out, (size_t)n * sizeof(int16_t));
                        cache += n;
                        left -= n;
                    }
                    apply_gain(res->data, out, frames);
                }
                if (speech) s_tx_open_until = now_ms() + TX_HANGOVER_MS;
                mic_send(out, bytes);
            }
        }
        echo_probe_out(res->data, frames, probe_talking, vad, speech, avg, near_level, barged);

        int64_t t = now_ms();
        if (t - last_diag > 1500) {
            last_diag = t;
            ESP_LOGI(TAG, "diag mic=%d vad=%d near=%d bar=%d session=%d authed=%d talking=%d "
                     "afe_free=%.2f mic_ovf=%u int=%u psram=%u",
                     avg, (int)vad, (int)speech, near_level, (int)s_session_active,
                     (int)s_authed, (int)sandy_talking, res->ringbuff_free_pct,
                     (unsigned)s_mic_overruns,
                     (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                     (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
        }
    }
}

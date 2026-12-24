// The echo reference: what the amp played, kept so the echo cancelling can take it out of what
// the mics hear. spk_task writes it (ref_push); mic_task pairs it with its samples.

#include "sandy_voice_priv.h"

#include <string.h>

#include "freertos/task.h"

#include "esp_log.h"
#include "esp_timer.h"

static const char *TAG = "voice";

// The echo reference: every sample handed to the amp, silence included, in order, at 16 kHz.
// The amp never stops (spk_task writes silence when there is nothing to say), so a sample's
// place in this ring is its place on the amp's clock; the mic side pairs each mic sample with
// the reference sample played at the same moment (ref_pair_*), never with "whatever is queued".
#define REF_RING_MASK      (REF_RING_SAMPLES - 1)
// What the amp still has queued when a write returns: the whole DMA ring (6 × 240 at 24 kHz).
#define SPK_DMA_QUEUED_16K (6 * 240 * 2 / 3)
// One writer (spk_task) and one reader (mic_task) that stays far behind the writer, so the
// samples are copied with no lock; only the two counters are read and written under s_ref_mux.
// No PSRAM access inside it: with interrupts off on a core while the other writes flash (cache
// off), that access stalls and the interrupt watchdog restarted her.
int16_t *s_ref_ring;

static portMUX_TYPE s_ref_mux = portMUX_INITIALIZER_UNLOCKED;
static int64_t s_ref_written;      // reference samples ever written (under s_ref_mux)
static int64_t s_ref_written_us;   // when the amp took the last of them (under s_ref_mux)

// Down to 16 kHz for the ring: up 2 (zero-stuffed to 48 kHz), a 40-tap low-pass at 7 kHz,
// down 3, done as two 20-tap phases at 24 kHz. Her voice between 8 and 12 kHz used to fold
// into the band the echo cancelling works in (the mics hear nothing there), as noise it can
// never match. Coefficients: Kaiser (beta 6) windowed sinc, Q15, each phase summing to 1.
#define REF_LPF_PHASE  20
// Its delay, in 16 kHz samples ((40 - 1) / 2 at 48 kHz): ref_measure takes it into the pairing.
#define REF_LPF_DELAY_16K  6
static const int16_t REF_LPF[2][REF_LPF_PHASE] = {
    { -13, -21, 166, -67, -574, 727, 1016, -2877, -357, 13419,
      18417, 5996, -3325, -755, 1421, -165, -427, 161, 60, -34 },
    { -34, 60, 161, -427, -165, 1421, -755, -3325, 5996, 18417,
      13419, -357, -2877, 1016, 727, -574, -67, 166, -21, -13 },
};
#define REF_PIECE  (SPK_CHUNK_BYTES / (int)sizeof(int16_t))

void ref_push(const int16_t *sp, int ns) {
    // The last REF_LPF_PHASE - 1 samples of the chunk before, then this one.
    static int16_t x[REF_LPF_PHASE - 1 + REF_PIECE];
    static int next;   // 48 kHz place of the next output, from this chunk's first sample
    static int16_t ref[REF_PIECE * 2 / 3 + 2];
    while (ns > 0) {
        const int take = ns < REF_PIECE ? ns : REF_PIECE;
        memcpy(x + REF_LPF_PHASE - 1, sp, (size_t)take * sizeof(int16_t));
        int k = 0;
        for (; (next >> 1) < take; next += 3) {
            const int16_t *c = REF_LPF[next & 1];
            const int16_t *in = x + REF_LPF_PHASE - 1 + (next >> 1);
            int32_t acc = 1 << 14;
            for (int j = 0; j < REF_LPF_PHASE; j++) acc += (int32_t)c[j] * in[-j];
            acc >>= 15;
            ref[k++] = (int16_t)(acc > 32767 ? 32767 : acc < -32768 ? -32768 : acc);
        }
        next -= 2 * take;
        memmove(x, x + take, (REF_LPF_PHASE - 1) * sizeof(int16_t));
        sp += take;
        ns -= take;

        const int64_t at = esp_timer_get_time();
        taskENTER_CRITICAL(&s_ref_mux);
        const int64_t w = s_ref_written;
        taskEXIT_CRITICAL(&s_ref_mux);
        for (int j = 0; j < k; j++) s_ref_ring[(w + j) & REF_RING_MASK] = ref[j];
        taskENTER_CRITICAL(&s_ref_mux);
        s_ref_written = w + k;
        s_ref_written_us = at;
        taskEXIT_CRITICAL(&s_ref_mux);
    }
}

// The pairing of mic and reference samples: mic sample c goes with reference sample
// c + s_ref_offset, the one the amp plays at the moment c is heard, plus VOICE_REF_LEAD_MS
// so the reference stays ahead of its echo. Measured from both I2S clocks (ref_measure),
// set once they run, again as each call opens, and whenever it slips between replies.
static int64_t s_ref_offset;
static bool s_ref_aligned;
volatile bool s_ref_realign;   // the session manager asks; mic_task sets it

// mic_task, after each read: where the amp is now against how many mic samples are in.
// The last second of readings must agree before the pairing is set or moved: one reading
// wobbles by up to a DMA buffer (10 ms, 160 samples), their mean by a few samples.
#define REF_READINGS   10
void ref_measure(int64_t mic_heard) {
    static int64_t seen[REF_READINGS];
    static int at, n;   // next slot; readings held, up to REF_READINGS
    taskENTER_CRITICAL(&s_ref_mux);
    const int64_t w = s_ref_written, w_us = s_ref_written_us;
    taskEXIT_CRITICAL(&s_ref_mux);
    if (!w_us) return;
    // The ring place of the sample on the amp now; the low-pass put each one a few places on.
    const int64_t playing = w - SPK_DMA_QUEUED_16K + REF_LPF_DELAY_16K +
                            (esp_timer_get_time() - w_us) * VOICE_IN_RATE / 1000000;
    seen[at] = playing - mic_heard;
    at = (at + 1) % REF_READINGS;
    if (n < REF_READINGS && ++n < REF_READINGS) return;
    int64_t lo = seen[0], hi = seen[0], sum = 0;
    for (int i = 0; i < REF_READINGS; i++) {
        if (seen[i] < lo) lo = seen[i];
        if (seen[i] > hi) hi = seen[i];
        sum += seen[i];
    }
    if (hi - lo > 240) return;   // moving: a stall just now, wait for it to settle
    const int64_t offset = sum / REF_READINGS + VOICE_REF_LEAD_MS * VOICE_IN_RATE / 1000;
    // Between replies a stall that cost either side samples is taken back; never while she
    // talks, where a jump costs the cancelling what it has learned.
    const bool quiet = !s_playing && now_ms() - s_last_rx_audio_ms > 1000;
    const int64_t off_by = offset - s_ref_offset;
    if (s_ref_aligned && !s_ref_realign && !(quiet && (off_by > 80 || off_by < -80))) return;
    if (s_ref_aligned && off_by) {
        ESP_LOGI(TAG, "echo reference realigned (moved %+lld samples)", (long long)off_by);
    } else if (!s_ref_aligned) {
        ESP_LOGI(TAG, "echo reference aligned to the amp's clock");
    }
    s_ref_offset = offset;
    s_ref_aligned = true;
    s_ref_realign = false;
}

// mic_task: the reference for mic samples [c, c + n): silence where the ring has none.
void ref_pair(int64_t c, int16_t *out, int n) {
    memset(out, 0, (size_t)n * sizeof(int16_t));
    if (!s_ref_aligned) return;
    const int64_t from = c + s_ref_offset;
    taskENTER_CRITICAL(&s_ref_mux);
    const int64_t w = s_ref_written;
    taskEXIT_CRITICAL(&s_ref_mux);
    // Kept a second clear of the writer, which may be filling the oldest slots right now.
    for (int i = 0; i < n; i++) {
        const int64_t r = from + i;
        if (r < w && r >= w - REF_RING_SAMPLES / 2) out[i] = s_ref_ring[r & REF_RING_MASK];
    }
}

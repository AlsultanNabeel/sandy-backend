// The mics and the esp-sr audio front end that cleans them: mic_task reads both and pairs them
// with the echo reference, feed_task hands them to the front end.

#include "sandy_voice.h"
#include "sandy_voice_priv.h"
#include "sandy_audio_ctl.h"
#include "sandy_echo_probe.h"
#include "sandy_health.h"

#include <math.h>   // sqrt for the per-mic level meters
#include <stdlib.h>

#include "freertos/task.h"

#include "esp_afe_config.h"
#include "esp_afe_sr_models.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_wn_iface.h"
#include "model_path.h"

static const char *TAG = "voice";

// The audio front end: spk_task keeps a 16 kHz copy of what the amp plays (the
// reference, s_ref_ring); mic_task feeds it with both mics; proc_task reads one clean voice back.
const esp_afe_sr_iface_t *s_afe;
esp_afe_sr_data_t *s_afe_data;
static int s_afe_feed_chunk;                  // samples per channel per feed()
static srmodel_list_t *s_models;              // esp-sr models from the "model" partition
bool s_wake_ready;                     // a wake word model is running

#if ENABLE_SERVO
// Per-mic first-difference energy (~400 ms smoothing): which side the caller is on.
volatile int s_ear_l, s_ear_r;
#endif

// ~100 ms frames at 16 kHz.
#define MIC_FRAME_SAMPLES   1600
// A mic failing this long gets its channel restarted; this many restarts in a row is a fault.
#define MIC_RESTART_AFTER_MS       2000
#define MIC_RESTARTS_BEFORE_FAULT  3

// Only the mic's own fault is cleared by its recovery.
static volatile bool s_mic_fault;

// Mic frames (left, right, reference) from mic_task to feed_task.
StreamBufferHandle_t s_mic_q;
static volatile bool s_update_hold;       // an update is writing flash: feed nothing

// The audio front end (esp-sr AFE), set up once: input "MMR" = left mic, right mic, the
// reference. Echo cancelling, the two mics separated into one voice (BSS), voice activity
// and the wake word run in one pipeline tuned for exactly this chip. False when it cannot
// start (no models, no memory): she stays deaf rather than streaming the room.
bool afe_init(void) {
    s_models = esp_srmodel_init("model");
    afe_config_t *cfg = afe_config_init("MMR", s_models, AFE_TYPE_SR, AFE_MODE_HIGH_PERF);
    if (!cfg) {
        ESP_LOGE(TAG, "audio front end: no configuration");
        return false;
    }
    cfg->wakenet_init = cfg->wakenet_model_name != NULL;
    cfg->wakenet_mode = DET_MODE_90;
    // A fixed gain follows it (VOICE_MIC_GAIN_SHIFT): the levels below were tuned on that.
    cfg->agc_init = false;
    // Always the microphone's channel. Left to itself it hands the choice to the wake word
    // from the second wake on, and that channel came out flat: she woke and heard nothing.
    cfg->fixed_output_channel = true;
    cfg->vad_min_noise_ms = VOICE_VAD_END_MS;
    cfg->memory_alloc_mode = AFE_MEMORY_ALLOC_MORE_PSRAM;
    cfg->afe_perferred_core = 1;
    cfg->afe_perferred_priority = 7;
    s_wake_ready = cfg->wakenet_init;
    s_afe = esp_afe_handle_from_config(cfg);
    s_afe_data = s_afe ? s_afe->create_from_config(cfg) : NULL;
#if ENABLE_REMOTE
    afe_config_print(cfg);   // dev: the echo settings in force, for the echo probe's report
#endif
    afe_config_free(cfg);
    if (!s_afe_data) {
        ESP_LOGE(TAG, "audio front end did not start (psram free=%u)",
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_SPIRAM));
        return false;
    }
    s_afe_feed_chunk = s_afe->get_feed_chunksize(s_afe_data);
    ESP_LOGI(TAG, "audio front end up: %d samples x %d channels, wake word %s",
             s_afe_feed_chunk, s_afe->get_feed_channel_num(s_afe_data),
             s_wake_ready ? "on" : "OFF");
    s_afe->print_pipeline(s_afe_data);
    return true;
}

// Hands the mic task's frames (left, right, reference) to the front end in its chunk size.
// Its own task: feed() can hold for tens of ms, and the mic must never wait for it.
void feed_task(void *arg) {
    const size_t chunk = (size_t)s_afe_feed_chunk * 3 * sizeof(int16_t);
    int16_t *feed = malloc(chunk);
    if (!feed) {
        ESP_LOGE(TAG, "front-end feed buffer alloc failed");
        status_set(SANDY_PART_VOICE, SANDY_ST_LOW_MEMORY);
        vTaskDelete(NULL);
        return;
    }
    size_t fill = 0;
    health_watch();
    for (;;) {
        health_feed();
        fill += xStreamBufferReceive(s_mic_q, (uint8_t *)feed + fill, chunk - fill,
                                     pdMS_TO_TICKS(1000));
        if (fill < chunk) continue;
        fill = 0;
        if (s_update_hold) continue;
        echo_probe_feed(feed, s_afe_feed_chunk);
        s_afe->feed(s_afe_data, feed);
    }
}

// Reads both mics, applies each one's gain and mute, pairs each sample with the reference
// (what the amp played as it was heard) and queues them for feed_task.
void mic_task(void *arg) {
    // Stereo: 2 int32 slots per frame.
    int32_t *raw = malloc(MIC_FRAME_SAMPLES * 2 * sizeof(int32_t));
    int16_t *frames3 = malloc((size_t)MIC_FRAME_SAMPLES * 3 * sizeof(int16_t));
    int16_t *ref = malloc((size_t)MIC_FRAME_SAMPLES * sizeof(int16_t));
    if (!raw || !frames3 || !ref) {
        // The allocations fail independently; free all (free(NULL) is a no-op).
        free(raw);
        free(frames3);
        free(ref);
        ESP_LOGE(TAG, "mic buffers alloc failed");
        status_set(SANDY_PART_VOICE, SANDY_ST_LOW_MEMORY);   // S4.2: no subsystem fails silently
        vTaskDelete(NULL);
        return;
    }
    // Mic samples read since boot: a sample's number is its moment on the mic's clock.
    static int64_t s_mic_heard;
    // A high-pass per mic (second-order Butterworth at VOICE_MIC_HPF_HZ): takes the DC off,
    // and the Wi-Fi's own transmit bursts, which reach the mics as a rumble under 300 Hz.
    float hb0, hb1, hb2, ha1, ha2;
    {
        const float w = 2.0f * (float)M_PI * VOICE_MIC_HPF_HZ / VOICE_IN_RATE;
        const float c = cosf(w), al = sinf(w) / (2.0f * 0.70710678f), a0 = 1.0f + al;
        hb0 = (1.0f + c) / 2.0f / a0;
        hb1 = -(1.0f + c) / a0;
        hb2 = hb0;
        ha1 = -2.0f * c / a0;
        ha2 = (1.0f - al) / a0;
    }
    float hx1[2] = {0}, hx2[2] = {0}, hy1[2] = {0}, hy2[2] = {0};
    bool first_frame = true;
    int64_t failing_since = 0;   // first failed read of the current run, 0 = reading fine
    int restarts = 0;            // channel restarts without a good read in between
#if ENABLE_SERVO
    int32_t ear_prev_l = 0, ear_prev_r = 0;
#endif

    health_watch();
    for (;;) {
        health_feed();
        size_t bytes_read = 0;
        // Bounded wait so a wedged I2S stays observable.
        esp_err_t rd = i2s_channel_read(s_rx_chan, raw, MIC_FRAME_SAMPLES * 2 * sizeof(int32_t),
                                        &bytes_read, pdMS_TO_TICKS(1000));
        if (rd != ESP_OK) {
            // A timeout already waited; any other error returns at once and would spin.
            if (rd != ESP_ERR_TIMEOUT) vTaskDelay(pdMS_TO_TICKS(10));
            if (!failing_since) {
                failing_since = now_ms();
                ESP_LOGW(TAG, "mic read failed (%s)", esp_err_to_name(rd));
            } else if (now_ms() - failing_since > MIC_RESTART_AFTER_MS) {
                // Still failing: restart the mic channel, and say so once it stays dead.
                failing_since = now_ms();
                i2s_channel_disable(s_rx_chan);
                esp_err_t en = i2s_channel_enable(s_rx_chan);
                ESP_LOGW(TAG, "mic restarted (%s), try %d", esp_err_to_name(en), restarts + 1);
                if (++restarts == MIC_RESTARTS_BEFORE_FAULT) {
                    s_mic_fault = true;
                    status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
                }
            }
            continue;
        }
        if (failing_since) {
            ESP_LOGI(TAG, "mic reading again");
            failing_since = 0;
            restarts = 0;
            if (s_mic_fault) {
                s_mic_fault = false;
                status_set(SANDY_PART_VOICE, SANDY_ST_OK);
            }
        }
        if (first_frame) {
            first_frame = false;
            // Missing from a boot log = I2S RX delivers nothing (wiring/config).
            ESP_LOGI(TAG, "mic up (first frame, %u bytes)", (unsigned)bytes_read);
        }
        int frames = bytes_read / (2 * sizeof(int32_t));
        // Mic samples heard before this block; the block's last one was heard just now.
        const int64_t heard = s_mic_heard;
        s_mic_heard += frames;
        ref_measure(s_mic_heard);
        // The reference for this block: what the amp played as each sample was heard.
        ref_pair(heard, ref, frames);
        // Snapshot controls once per frame so a change can't split a block.
        const int  gain_l  = mic_get_gain(MIC_LEFT);
        const int  gain_r  = mic_get_gain(MIC_RIGHT);
        const bool mute_l  = mic_is_muted(MIC_LEFT);
        const bool mute_r  = mic_is_muted(MIC_RIGHT);
        int64_t sum_sq_l = 0, sum_sq_r = 0;   // per-mic level, for the meters
#if ENABLE_SERVO
        int64_t sum_dl = 0, sum_dr = 0;
#endif
        for (int i = 0; i < frames; i++) {
            // 24-bit data left-justified in 32-bit slots: >>16 keeps full headroom.
            int32_t in[2] = {
                mic_apply(raw[2 * i]     >> 16, gain_l, mute_l),
                mic_apply(raw[2 * i + 1] >> 16, gain_r, mute_r),
            };
            int16_t ch[2];
            for (int c = 0; c < 2; c++) {
                const float x = (float)in[c];
                const float y = hb0 * x + hb1 * hx1[c] + hb2 * hx2[c] - ha1 * hy1[c] - ha2 * hy2[c];
                hx2[c] = hx1[c]; hx1[c] = x;
                hy2[c] = hy1[c]; hy1[c] = y;
                ch[c] = (int16_t)(y > 32767.0f ? 32767 : y < -32768.0f ? -32768 : (int32_t)y);
            }
            sum_sq_l += (int64_t)ch[0] * ch[0];
            sum_sq_r += (int64_t)ch[1] * ch[1];
#if ENABLE_SERVO
            // Ears keep the higher-gain view for L/R resolution (she's silent during the wake word).
            int32_t le = raw[2 * i]     >> VOICE_MIC_GAIN_SHIFT;
            int32_t re = raw[2 * i + 1] >> VOICE_MIC_GAIN_SHIFT;
            sum_dl += (le > ear_prev_l) ? (le - ear_prev_l) : (ear_prev_l - le);
            sum_dr += (re > ear_prev_r) ? (re - ear_prev_r) : (ear_prev_r - re);
            ear_prev_l = le;
            ear_prev_r = re;
#endif
            frames3[3 * i]     = ch[0];
            frames3[3 * i + 1] = ch[1];
            frames3[3 * i + 2] = ref[i];
        }
        // To the feeder; never wait here, or the mic's DMA overruns and samples are lost.
        const size_t want = (size_t)frames * 3 * sizeof(int16_t);
        if (xStreamBufferSpacesAvailable(s_mic_q) >= want) {
            xStreamBufferSend(s_mic_q, frames3, want, 0);
        } else {
            // The feeder fell half a second behind (core 1 too busy): this block is lost,
            // mic and reference together, so the pairing holds.
            static int64_t s_drop_logged;
            if (now_ms() - s_drop_logged > 5000) {
                s_drop_logged = now_ms();
                ESP_LOGW(TAG, "echo cancelling fell behind — a mic block dropped");
            }
        }
#if ENABLE_SERVO
        s_ear_l = (s_ear_l * 3 + (int)(sum_dl / (frames ? frames : 1))) / 4;
        s_ear_r = (s_ear_r * 3 + (int)(sum_dr / (frames ? frames : 1))) / 4;
#endif
        // Per-mic RMS post-gain/mute, so testing one mic at a time shows the truth.
        if (frames > 0) {
            mic_report_levels((int)sqrt((double)(sum_sq_l / frames)),
                              (int)sqrt((double)(sum_sq_r / frames)));
        }
    }
}

void voice_hold_for_update(bool hold) {
    s_update_hold = hold;
    ESP_LOGW(TAG, "echo cancelling %s for an update", hold ? "paused" : "back on");
}

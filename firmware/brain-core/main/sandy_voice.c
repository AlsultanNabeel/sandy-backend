// Real-time voice link: I2S mic/speaker <-> /voice WebSocket.
// Protocol (matches cloud/app/api/voice_ws/session.py):
//   1. WSS connect, send {"type":"hello","device_id":"...","ts":<unix_ms>,"hmac":"<hex>"[,"kv":2]}
//      hmac = HMAC-SHA256(key, device_id + str(ts)); key = own key ("kv":2) or shared SANDY_WS_HMAC_KEY.
//   2. Wait for {"type":"auth_ok"}.
//   3. Up: PCM 16-bit LE 16 kHz mono. Down: PCM 16-bit LE 24 kHz mono.
//      Control frames, read by "type": auth_ok, mood, end_turn, interrupted, working, ping,
//      and {"type":"error","msg":"<code>"} (on_server_error lists the codes).
//      Up control: {"type":"barge_in"} the moment someone talks over her (she is already silent here).
// Both mics and the speaker reference go through the esp-sr audio front end (echo cancelling,
// the two mics separated into one voice, voice detection, the wake word); only speech goes up.

#include "sandy_events.h"
#include "sandy_psram.h"
#include "sandy_clock.h"
#include "sandy_reach.h"
#include "sandy_voice.h"
#include "sandy_voice_priv.h"
#include "config.h"
#include "sandy_identity.h"
#include "sandy_types.h"

#include <ctype.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/stream_buffer.h"
#include "freertos/semphr.h"

#include "esp_log.h"
#include "esp_timer.h"
#include "esp_websocket_client.h"
#include "sandy_ws_tls.h"
#include "esp_crt_bundle.h"
#include "esp_netif.h"
#include "driver/i2s_std.h"
#include "mbedtls/md.h"
#include "mbedtls/platform_util.h"   // zeroize key bytes
#include "nvs.h"
#include "esp_heap_caps.h"

#include "esp_afe_sr_iface.h"
#include "esp_afe_sr_models.h"
#include "esp_afe_config.h"
#include "esp_wn_iface.h"
#include "model_path.h"

#include "sandy_wifi.h"
#include "sandy_status.h"
#include "sandy_audio_ctl.h"
#include "sandy_net_busy.h"
#include "sandy_health.h"
#include "sandy_echo_probe.h"
#include "sandy_clips.h"
#include "sandy_say_rules.h"
#include "sandy_rx_rules.h"
#include <math.h>   // sqrt for the per-mic level meters
#if ENABLE_BUZZER
#include "sandy_buzzer.h"
#endif
#if ENABLE_SERVO
#include "sandy_servo.h"
#endif

static const char *TAG = "voice";

i2s_chan_handle_t s_rx_chan;   // INMP441 mic
i2s_chan_handle_t s_tx_chan;   // MAX98357 amp

// When the WS dropped mid-session (0 = up). Outside the wake-word guard: always written.
_Atomic int64_t s_link_lost_ms;

// The WS (paid link) is up only between a wake word and the following silence.
volatile bool s_session_active;       // WS up + mic streaming
volatile bool s_wake_req;             // wake heard; manager should open
_Atomic int64_t s_wake_tone_until;   // the "heard you" tone plays until then
#if ENABLE_SERVO
// The tone, the radio's TLS handshake and the neck at once froze the board on the wake word
// (14 Dec 2026): the neck turns last, once the call is open (neck_turn_tick).
_Atomic int s_turn_to = -1;           // angle toward the caller, or -1
_Atomic int64_t s_turn_by;            // turn by then even with no call
#endif
_Atomic int64_t s_session_voice_ms;  // last user/Sandy activity while open
int64_t s_session_open_ms;            // when this session opened

// Below this largest internal block, a failed open is out-of-memory, not network.
// Measured: sessions open fine at 6144 (TLS uses PSRAM); the "before open" log prints it.
#define WS_TASK_MIN_BLOCK   4096

// Durations use the monotonic clock: SNTP steps the wall clock.
int64_t now_ms(void) {
    return esp_timer_get_time() / 1000;
}

static int64_t max_ms(int64_t a, int64_t b) {
    return a > b ? a : b;
}

// The hello must fall inside the server's 30 s replay window, so no session opens until
// the clock is set (sandy_clock.c, started by app_main once there is a network).
#define CLOCK_UNSET_SHOW_MS  60000   // after this long unset, she says so

#if SANDY_RADIO
static bool s_call_over_radio;               // this call opened while the radio was wanted
// How long a quiet call stays open: shorter or longer over the radio (RADIO_CALL_IDLE_MS).
#define CALL_IDLE_MS() (s_call_over_radio ? RADIO_CALL_IDLE_MS : VOICE_SESSION_IDLE_MS)
#else
#define CALL_IDLE_MS() (VOICE_SESSION_IDLE_MS)
#endif

// Mic DMA buffers the reader was too late for (the driver overwrote them): each one is 10 ms
// heard by nobody, and a slip in the echo reference's pairing until ref_measure moves it.
volatile uint32_t s_mic_overruns;

static bool IRAM_ATTR on_mic_overrun(i2s_chan_handle_t h, i2s_event_data_t *e, void *ctx) {
    (void)h; (void)e; (void)ctx;
    s_mic_overruns++;
    return false;   // woke no task
}

// Checked, not asserted: a mis-wired mic must disable voice, not abort the board.
#define I2S_TRY(what, call)                                                    \
    do {                                                                       \
        err = (call);                                                          \
        if (err != ESP_OK) {                                                   \
            ESP_LOGE(TAG, "i2s %s: %s", (what), esp_err_to_name(err));         \
            goto fail;                                                         \
        }                                                                      \
    } while (0)

static esp_err_t i2s_start(void) {
    esp_err_t err;

    // Mic: two INMP441 on I2S_NUM_0, RX, 32-bit STEREO (one per slot), mixed to mono.
    // Mono mode read the empty slot.
    i2s_chan_config_t rx_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    // 10 ms buffers, ten to a read: a read returns as its last sample is heard, which is
    // what the echo reference is timed against (ref_measure: a reading wobbles by one buffer,
    // so its 240-sample bar needs them at 160). Eight of them: 80 ms of slack.
    rx_cfg.dma_frame_num = VOICE_IN_RATE / 100;
    rx_cfg.dma_desc_num = 8;
    I2S_TRY("mic channel", i2s_new_channel(&rx_cfg, NULL, &s_rx_chan));
    i2s_std_config_t rx_std = {
        .clk_cfg  = I2S_STD_CLK_DEFAULT_CONFIG(VOICE_IN_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT,
                                                        I2S_SLOT_MODE_STEREO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = PIN_I2S_MIC_SCK,
            .ws   = PIN_I2S_MIC_WS,
            .dout = I2S_GPIO_UNUSED,
            .din  = PIN_I2S_MIC_SD,
            .invert_flags = {0},
        },
    };
    I2S_TRY("mic std mode", i2s_channel_init_std_mode(s_rx_chan, &rx_std));
    const i2s_event_callbacks_t rx_cbs = { .on_recv_q_ovf = on_mic_overrun };
    I2S_TRY("mic overrun count", i2s_channel_register_event_callback(s_rx_chan, &rx_cbs, NULL));
    I2S_TRY("mic enable", i2s_channel_enable(s_rx_chan));

    // Speaker: MAX98357 on I2S_NUM_1, TX, 16-bit 24 kHz.
    i2s_chan_config_t tx_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_MASTER);
    // Underrun plays silence, not a repeat of the last DMA block.
    tx_cfg.auto_clear_after_cb = true;
    // ~60 ms DMA, kept small: the AEC reference is aligned to this depth. Jitter is PSRAM's job.
    tx_cfg.dma_frame_num = 240;
    I2S_TRY("amp channel", i2s_new_channel(&tx_cfg, &s_tx_chan, NULL));
    i2s_std_config_t tx_std = {
        .clk_cfg  = I2S_STD_CLK_DEFAULT_CONFIG(VOICE_OUT_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT,
                                                        I2S_SLOT_MODE_MONO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = PIN_I2S_SPK_BCLK,
            .ws   = PIN_I2S_SPK_LRC,
            .dout = PIN_I2S_SPK_DIN,
            .din  = I2S_GPIO_UNUSED,
            .invert_flags = {0},
        },
    };
    I2S_TRY("amp std mode", i2s_channel_init_std_mode(s_tx_chan, &tx_std));
    // Preload silence so the first DMA cycle isn't stale buffer contents.
    {
        static const uint8_t zeros[1440] = {0};
        size_t loaded = 0, w = 0;
        for (int i = 0; i < 8 && i2s_channel_preload_data(s_tx_chan, zeros, sizeof(zeros), &w) == ESP_OK && w > 0; i++) {
            loaded += w;
        }
        (void)loaded;
    }
    I2S_TRY("amp enable", i2s_channel_enable(s_tx_chan));
    return ESP_OK;

fail:
    // Release both channels so a retry isn't blocked; disable() may warn, harmless.
    if (s_tx_chan) {
        i2s_channel_disable(s_tx_chan);
        i2s_del_channel(s_tx_chan);
        s_tx_chan = NULL;
    }
    if (s_rx_chan) {
        i2s_channel_disable(s_rx_chan);
        i2s_del_channel(s_rx_chan);
        s_rx_chan = NULL;
    }
    return err;
}
#undef I2S_TRY

// Internal SRAM after every call vs. the first call: a leak keeps falling,
// fragmentation settles.
static void session_heap_report(void) {
    static uint32_t s_first_free;
    static uint32_t s_sessions;

    uint32_t freeb = (uint32_t)heap_caps_get_free_size(MALLOC_CAP_INTERNAL);
    uint32_t large = (uint32_t)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL);
    s_sessions++;
    if (s_first_free == 0) s_first_free = freeb;

    ESP_LOGI(TAG, "session %u done: internal free=%u largest=%u  (%+d since first)",
             (unsigned)s_sessions, (unsigned)freeb, (unsigned)large,
             (int)freeb - (int)s_first_free);
}

// The one way a session ends. Releases, in order: socket, network claim,
// command model, face. `why` is kept as the call's end event (sandy_events.h), with the
// call's playback and the socket's last error.
static void session_end(const char *why) {
    char err[96];
    ws_err_take(err, sizeof(err));
    char d[160];
    call_play_report(d, sizeof(d));
    if (err[0]) {
        const size_t n = strlen(d);
        snprintf(d + n, sizeof(d) - n, "; %s", err);
    }
    events_add("call", why, d);
    s_session_active = false;
    VOICE_SESSION(false);
    s_link_lost_ms = 0;
    // A close frame plus the client's stop: bounded by its network timeout, not by us.
    health_unwatch();
    ws_close();
    health_watch();
    net_release(NET_OWNER_VOICE);   // socket gone: updates may run again
    VOICE_FACE(MOOD_IDLE);
    VOICE_LED(LED_STATE_IDLE);
}

// After session_end: the tone and face the server's reason asked for (server_ended), once.
static void end_cue(void) {
#if ENABLE_BUZZER
    if (s_end_melody != MELODY_NONE) buzzer_play(s_end_melody);
#endif
    if (s_end_mood < MOOD_COUNT) VOICE_FACE(s_end_mood);
    s_end_melody = MELODY_NONE;
    s_end_mood = MOOD_COUNT;
}

// From the session manager: the Wi-Fi status after a few seconds without it.
static void net_tick(void) {
    static int64_t down_since;
    if (wifi_sandy_is_connected()) {
        down_since = 0;
        return;
    }
    if (!down_since) down_since = now_ms();
    // After ~5 s: a normal boot's DHCP takes a couple of seconds.
    if (now_ms() - down_since > 5000) {
        status_set(SANDY_PART_NET, wifi_sandy_password_rejected() ? SANDY_ST_WIFI_BAD_PASS
                                                                  : SANDY_ST_NO_WIFI);
    }
}

// SNTP gets this long before the server's own answer is asked for the time.
#define CLOCK_SNTP_WAIT_MS    15000
// And then once in this long while the clock stays unset (each ask is one TLS handshake).
#define CLOCK_SERVER_RETRY_MS 60000

// The server's HTTPS answer sets the clock through its Date header (clock_http_event) on a
// network that shuts UDP 123, where SNTP never answers. Blocks up to the probe's deadline.
static void clock_from_server(void) {
    static int64_t asked_at;
    if (asked_at && now_ms() - asked_at < CLOCK_SERVER_RETRY_MS) return;
    asked_at = now_ms();
    health_unwatch();
    reach_probe();
    health_watch();
}

// From the session manager: resync after a refusal, and say so when it stays unset.
static void clock_tick(void) {
    static bool resyncing;
    if (clock_refused() && !resyncing && !s_session_active) {
        resyncing = true;
        clock_resync();
    }
    if (!clock_refused()) resyncing = false;
    if (!clock_ok() && !s_session_active && wifi_sandy_is_connected() &&
        (clock_refused() ||
         (clock_started_ms() && now_ms() - clock_started_ms() > CLOCK_SNTP_WAIT_MS))) {
        clock_from_server();
    }
    if (clock_ok()) {
        status_set(SANDY_PART_CLOCK, SANDY_ST_OK);
    } else if (clock_started_ms() && now_ms() - clock_started_ms() > CLOCK_UNSET_SHOW_MS) {
        status_set(SANDY_PART_CLOCK, SANDY_ST_NO_CLOCK);
    }
}

#if ENABLE_SERVO
// The turn toward the caller, kept back until the call is open.
static void neck_turn_tick(void) {
    const int angle = s_turn_to;
    if (angle < 0 || (!s_authed && now_ms() < s_turn_by)) return;
    s_turn_to = -1;
    servo_move_to((uint8_t)angle);
}
#endif

static void voice_task(void *arg) {
    // She listens from boot, network or not: a wake word with no Wi-Fi gets a local
    // answer instead of silence. The network is the session manager's to wait for.
    if (i2s_start() != ESP_OK) {
        ESP_LOGE(TAG, "I2S init failed, voice disabled");
        status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
        vTaskDelete(NULL);
        return;
    }

    // 1 MB PSRAM ≈ 21 s at 24 kHz: Gemini streams faster than realtime (192 KB overflowed).
    // Their bytes in PSRAM, their control blocks here (sandy_psram.h).
    static StaticStreamBuffer_t spk_ctl, tx_ctl, preroll_ctl;
    s_spk_stream = psram_stream_new(1024 * 1024, &spk_ctl);
    s_tx_stream  = psram_stream_new(TX_STREAM_BYTES, &tx_ctl);
    s_preroll = psram_stream_new(PREROLL_BYTES, &preroll_ctl);
    s_ws_mutex = xSemaphoreCreateMutex();
    s_spk_wr_lock = xSemaphoreCreateMutex();
    s_rx_text = heap_caps_malloc(RX_TEXT_MAX, MALLOC_CAP_SPIRAM);
#if SANDY_RADIO
    // Without them there is no radio, and the voice goes on (radio_tick, spk_quiet check).
    static StaticStreamBuffer_t radio_ctl;
    s_radio_stream = psram_stream_new(RADIO_STREAM_BYTES, &radio_ctl);
    s_radio_mix = heap_caps_malloc(SPK_CHUNK_BYTES, MALLOC_CAP_SPIRAM);
    if (!s_radio_stream || !s_radio_mix) {
        ESP_LOGE(TAG, "radio buffers could not be allocated — no radio");
        psram_stream_free(s_radio_stream);
        heap_caps_free(s_radio_mix);
        s_radio_stream = NULL;
        s_radio_mix = NULL;
    }
#endif
    {
        size_t len;
        const uint8_t *pack = clips_pack(&len);
        // Only with a pack: without one there is nothing to say and nothing to hold.
        if (pack) s_say_buf = heap_caps_malloc(SPK_CHUNK_BYTES, MALLOC_CAP_SPIRAM);
        ESP_LOGI(TAG, "status clips: %s (%u bytes)",
                 !pack ? "none in this build" : s_say_buf ? "ready" : "no buffer, silent",
                 (unsigned)len);
    }
    if (!s_spk_stream || !s_tx_stream || !s_ws_mutex || !s_spk_wr_lock || !s_rx_text) {
        ESP_LOGE(TAG, "voice buffers could not be allocated — voice disabled");
        status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
        vTaskDelete(NULL);
        return;
    }

    // The reference the front end cancels against (spk_task writes, mic_task reads).
    s_ref_ring = heap_caps_calloc(REF_RING_SAMPLES, sizeof(int16_t), MALLOC_CAP_SPIRAM);
    static StaticStreamBuffer_t mic_ctl;
    s_mic_q = psram_stream_new(MIC_Q_BYTES, &mic_ctl);
    // BEFORE the audio tasks: they read the front end's handle and chunk size.
    if (!s_ref_ring || !s_mic_q || !afe_init()) {
        ESP_LOGE(TAG, "audio front end unavailable — voice disabled");
        status_set(SANDY_PART_VOICE, SANDY_ST_VOICE_OFF);
        vTaskDelete(NULL);
        return;
    }

    // Core 1: the amp (highest), the mics and the echo cancelling's feed, about all it has.
    // Core 0: Wi-Fi/TLS, the uplink (6, may wait), the front-end reader, the face. Separate
    // checks so the log says which failed.
    int audio_task_fail = 0;
    if (xTaskCreatePinnedToCore(ws_tx_task, "voice_tx", VOICE_TX_STACK, NULL, 6, NULL, 0) != pdPASS) {
        audio_task_fail++;
        ESP_LOGE(TAG, "audio task voice_tx create FAILED");
    }
    if (xTaskCreatePinnedToCore(spk_task, "voice_spk", 4096, NULL, 9, NULL, 1) != pdPASS) {
        audio_task_fail++;
        ESP_LOGE(TAG, "audio task voice_spk create FAILED");
    }
    if (xTaskCreatePinnedToCore(mic_task, "voice_mic", 4096, NULL, 8, NULL, 1) != pdPASS) {
        audio_task_fail++;
        ESP_LOGE(TAG, "audio task voice_mic create FAILED");
    }
    // The echo cancelling runs inside feed(): about two thirds of a core. Core 1, where the
    // front end's reader is not, and below the face (5) and the uplink (6): it takes what they
    // leave, the half-second queue covers its slow moments, and they never starve behind it.
    if (xTaskCreatePinnedToCore(feed_task, "voice_feed", 5120, NULL, 4, NULL, 1) != pdPASS) {
        audio_task_fail++;
        ESP_LOGE(TAG, "audio task voice_feed create FAILED");
    }
    // The front end's own worker runs on core 1; reading it can wait on core 0.
    if (xTaskCreatePinnedToCore(proc_task, "voice_proc", 6144, NULL, 8, NULL, 0) != pdPASS) {
        audio_task_fail++;
        ESP_LOGE(TAG, "audio task voice_proc create FAILED");
    }
    // She can hear now: booting is over (each part reports its own faults).
    status_set(SANDY_PART_SYSTEM, SANDY_ST_OK);
    if (audio_task_fail) {
        // Out of internal RAM for stacks: say so on her face.
        ESP_LOGE(TAG, "%d of 5 audio tasks did not start (heap_int free=%u largest=%u)",
                 audio_task_fail,
                 (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                 (unsigned)heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL));
        status_set(SANDY_PART_VOICE, SANDY_ST_LOW_MEMORY);
    }

    if (!s_wake_ready) {
        // Fail closed: without a wake word the mic stays local (no always-on streaming).
        // Command words still open a session if loaded.
        ESP_LOGE(TAG, "wake word unavailable — the microphone stays local "
                      "(sessions open only from a command word)");
    }

    // Session manager: the paid link is up only between a wake word and the silence after.
    health_watch();
    for (;;) {
        health_feed();
        net_tick();
        clock_tick();
#if ENABLE_SERVO
        neck_turn_tick();
#endif
#if SANDY_RADIO
        radio_tick();
        if (s_radio_active) {   // its own socket: none of the call's branches below are its
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }
#endif
        if (s_session_active && s_tx_send_since && now_ms() - s_tx_send_since > TX_STUCK_MS) {
            // An uplink write hung (unwatched, see tx_send_begin): the link is barely moving.
            // Stop the client so the write gives up (its socket times out, the lock it then
            // waits for is freed when the client's task stops), end the call, and dial again:
            // the conversation lives on the server, so the next call carries on with it.
            ESP_LOGW(TAG, "uplink send stuck for %d s — hanging up",
                     (int)((now_ms() - s_tx_send_since) / 1000));
            status_set(SANDY_PART_LINK, SANDY_ST_LINK_STALL);
            esp_websocket_client_handle_t c = s_client;   // stable: ws_tx_task holds the lock
            health_unwatch();
            if (c) esp_websocket_client_stop(c);
            health_watch();
            session_heap_report();
            session_end("stuck");
            // Once in two minutes at most: on a link that stays this bad, every call would hang
            // the same way, and each one opens a paid model session.
            static int64_t s_redialed_at;
            if (!s_redialed_at || now_ms() - s_redialed_at > 120000) {
                s_redialed_at = now_ms();
                s_wake_req = true;
            }
        }
        if (s_session_active && (s_auth_refused || clock_refused() || s_not_paired || s_server_ended)) {
            // Refused or ended by the server: end now (a clock refusal resyncs; see clock_tick).
            ESP_LOGW(TAG, "closing the session the server refused or ended");
            session_heap_report();
            session_end(s_auth_refused || s_not_paired ? "refused"
                        : clock_refused()             ? "clock_refused"
                                                      : "server_ended");
            // Not faults to back off from: the next wake word asks again, so a pairing in the
            // app takes effect at once.
            s_server_ended = false;
            s_not_paired = false;
            end_cue();
        } else if (s_session_active && s_server_closed) {
            s_server_closed = false;
            session_heap_report();
            session_end("server_closed");
        } else if (!s_session_active && s_wake_req && !identity_complete()) {
            // No server to call and no name to call it with: say so, not "no internet".
            s_wake_req = false;
            ESP_LOGW(TAG, "wake word, but this board is not set up");
            events_add("call", "not_opened", "not_set_up");
            status_set(SANDY_PART_IDENTITY, SANDY_ST_NOT_SET_UP);
#if ENABLE_BUZZER
            buzzer_play(MELODY_ERROR);
#endif
            VOICE_FACE(MOOD_CONFUSED);
            VOICE_LED(LED_STATE_IDLE);
        } else if (!s_session_active && s_wake_req && !wifi_sandy_is_connected()) {
            // Heard, but nowhere to send it: answer here, with a tone and a face.
            s_wake_req = false;
            ESP_LOGW(TAG, "wake word with no Wi-Fi");
            events_add("call", "not_opened", "no_wifi");
            status_set(SANDY_PART_NET, wifi_sandy_password_rejected() ? SANDY_ST_WIFI_BAD_PASS
                                                                      : SANDY_ST_NO_WIFI);
#if ENABLE_BUZZER
            buzzer_play(MELODY_SAD);
#endif
            VOICE_FACE(MOOD_WORRIED);
            VOICE_LED(LED_STATE_IDLE);
        } else if (!s_session_active && s_wake_req && !clock_ok()) {
            // The hello would be refused: say so here instead of opening a doomed call.
            s_wake_req = false;
            ESP_LOGW(TAG, "wake ignored: the clock is not set yet");
            events_add("call", "not_opened", "no_clock");
            status_set(SANDY_PART_CLOCK, SANDY_ST_NO_CLOCK);
#if ENABLE_BUZZER
            buzzer_play(MELODY_ERROR);
#endif
            VOICE_FACE(MOOD_CONFUSED);
            VOICE_LED(LED_STATE_IDLE);
        } else if (!s_session_active) {
            if (s_wake_req && s_auth_refused &&
                now_ms() - s_auth_refused_at < s_refused_backoff_ms) {
                s_wake_req = false;
                ESP_LOGW(TAG, "wake ignored: the server refused this device %d s ago",
                         (int)((now_ms() - s_auth_refused_at) / 1000));
                events_add("call", "not_opened", "refused_lately");
                status_set(s_refused_part, s_refused_status);
#if ENABLE_BUZZER
                buzzer_play(MELODY_ERROR);
#endif
                VOICE_FACE(MOOD_CONFUSED);
                VOICE_LED(LED_STATE_IDLE);
            } else if (s_wake_req && now_ms() < s_wake_tone_until) {
                // The radio starts once the tone is over. The wake stays pending, so what he
                // says meanwhile is kept (proc_task's preroll).
            } else if (s_wake_req) {
                s_wake_req = false;
                // The back-off is over: this call is a fresh try, and only a refusal of it
                // may end it. Left latched, the session manager closed every call a tick
                // after it opened, and her voice was gone until the power was cut.
                s_auth_refused = false;
                s_server_closed = false;   // a close of the call before belongs to it
                s_server_ended = false;
                s_end_melody = MELODY_NONE;
                s_end_mood = MOOD_COUNT;
                s_working_since = 0;
                s_call_authed = false;
                // One TLS session at a time (sandy_net_busy.h): wait out a short manifest fetch,
                // else drop the wake. Held until ws_close.
                for (int i = 0; i < 50 && !net_claim(NET_OWNER_VOICE); i++) {
                    vTaskDelay(pdMS_TO_TICKS(100));
                    health_feed();
                }
                if (net_owner() != NET_OWNER_VOICE) {
                    ESP_LOGW(TAG, "wake ignored: update in progress");
                    events_add("call", "not_opened", "updating");
                    VOICE_FACE(MOOD_IDLE);
                    VOICE_LED(LED_STATE_IDLE);
                    continue;
                }
                ESP_LOGI(TAG, "opening voice session");
                s_tx_open_until = 0;
                s_ref_realign = true;   // she is quiet now: re-measure the echo reference
                // Waits for the uplink's socket lock (one send: on a dripping link, tens of seconds).
                health_unwatch();
                const bool opened = ws_open();
                health_watch();
                if (opened) {
                    s_session_voice_ms = now_ms();
                    s_session_open_ms = now_ms();
                    call_play_start();
                    s_link_lost_ms = 0;
                    s_session_active = true;
#if SANDY_RADIO
                    s_call_over_radio = s_radio_want;   // its quiet end goes back to the radio
#endif
                    // The cushion is the last call's: starting each call at the smallest one
                    // made her first reply stop and start again until it had grown.
                    s_calm_replies = 0;
                    s_played_ms = 0;
                    VOICE_SESSION(true);
                    events_add("call", "open", NULL);
                } else {
                    // A failed open must clear the wake face and say why, or she stares, deaf.
                    unsigned largest = heap_caps_get_largest_free_block(MALLOC_CAP_INTERNAL);
                    ESP_LOGE(TAG, "ws open failed (int free=%u largest=%u)",
                             (unsigned)heap_caps_get_free_size(MALLOC_CAP_INTERNAL),
                             largest);
                    const char *failed;
                    if (!wifi_sandy_is_connected()) {
                        failed = "no_wifi";
                        status_set(SANDY_PART_NET, SANDY_ST_NO_WIFI);
                    } else if (largest < WS_TASK_MIN_BLOCK) {
                        // Not enough contiguous internal RAM for TLS.
                        failed = "low_memory";
                        status_set(SANDY_PART_LINK, SANDY_ST_LOW_MEMORY);
                    } else {
                        failed = "no_server";
                        status_set(SANDY_PART_LINK, SANDY_ST_NO_SERVER);
                    }
                    events_add("call", "open_failed", failed);
                    net_release(NET_OWNER_VOICE);   // ws_open left no socket behind
                }
            }
        } else if (s_link_lost_ms && !s_authed) {
            // Link down mid-call: hold the session within the grace window while the client re-auths.
            if ((now_ms() - s_link_lost_ms) < VOICE_RECONNECT_GRACE_MS) {
                s_session_voice_ms = now_ms();
            } else {
                ESP_LOGW(TAG, "link did not come back in %dms, ending session",
                         VOICE_RECONNECT_GRACE_MS);
                // Now, not on the next tick: the client's next failed reconnect lands first,
                // sets the link lost again and starts a second grace.
                session_heap_report();
                session_end("link_lost");
            }
        } else if (s_rx.mode == CALL_LISTEN) {
            // Listening: the server keeps the clocks (two hours, ten quiet minutes). These are
            // wider, for a server that died silently, so the mic is never left open for ever.
            const int64_t t = now_ms();
            if (t - s_rx.listen_since > VOICE_LISTEN_MAX_MS) {
                ESP_LOGW(TAG, "listening passed its %d min cap, closing", VOICE_LISTEN_MAX_MS / 60000);
                session_heap_report();
                session_end("listen_cap");
            } else if (t - s_session_voice_ms > VOICE_LISTEN_IDLE_MS) {
                ESP_LOGW(TAG, "listening with nobody talking for %d min, closing",
                         VOICE_LISTEN_IDLE_MS / 60000);
                session_heap_report();
                session_end("listen_idle");
            } else if (t - max_ms(s_last_rx_any_ms, s_rx.listen_since) > VOICE_LISTEN_DEAD_MS) {
                ESP_LOGW(TAG, "nothing from the server for %d s while listening, closing",
                         VOICE_LISTEN_DEAD_MS / 1000);
                session_heap_report();
                session_end("listen_dead");
            }
        } else if (!s_playing && now_ms() - s_session_open_ms > VOICE_SESSION_MAX_MS) {
            ESP_LOGW(TAG, "session reached its %d min cap, closing", VOICE_SESSION_MAX_MS / 60000);
            session_heap_report();
            session_end("cap");
        } else if (!s_playing &&
                   now_ms() - max_ms(s_last_rx_audio_ms, s_session_open_ms) > VOICE_NO_REPLY_MS) {
            // Speech keeps a session open, but not talk she never answers.
            ESP_LOGW(TAG, "%d s of talk with no reply from her, closing", VOICE_NO_REPLY_MS / 1000);
            session_heap_report();
            session_end("no_reply");
        } else if ((now_ms() - s_session_voice_ms) > CALL_IDLE_MS() && !s_playing) {
            ESP_LOGI(TAG, "session idle, closing");
            session_heap_report();
            session_end("idle");
        }
        vTaskDelay(pdMS_TO_TICKS(100));
    }
}

esp_err_t voice_init(void) {
    // 12 KB: aec_create_from_config goes deep.
    xTaskCreate(voice_task, "voice", 12288, NULL, 5, NULL);
    return ESP_OK;
}

#if ENABLE_ECHO_PROBE
void voice_dev_wake(void) {
    if (!s_session_active) s_wake_req = true;
}
#endif

bool voice_is_connected(void) {
    return s_authed;
}

bool voice_session_is_active(void) {
    return s_session_active;
}

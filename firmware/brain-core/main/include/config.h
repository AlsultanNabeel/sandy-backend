#pragma once

// ─── Feature flags ───
// 1 = enabled at boot. WIFI gates the control link / OTA / voice.
#define ENABLE_WIFI     1
#define ENABLE_FACE     1   // ST7789 display
#define ENABLE_SERVO    1
#define ENABLE_BUZZER   1   // passive piezo, two legs: GPIO 17 + GND
#define ENABLE_MOTORS   0
#define ENABLE_TOUCH    0
#define ENABLE_MIC      0   // MAX9814 clap mic
#define ENABLE_RANGE    1   // HC-SR04 distance sensor, optional: found at boot, or nothing
#define ENABLE_OTA      1   // needs WIFI: signed releases from the server
#define ENABLE_LINK     1   // needs WIFI: the control link, commands and heartbeat
#define ENABLE_VOICE    1   // needs WIFI
#define ENABLE_SPK_TEST 0   // triple-beep amp + speaker check
// Dev only (`idf.py -B build-dev -DSANDY_DEV=1 build`): signed image upload + log stream on
// the LAN. Every other build defines SANDY_RETAIL (main/CMakeLists.txt) and closes them.
// نسخة البيع هي الافتراضية؛ نسخة التطوير بس بطلب صريح.
#if defined(SANDY_RETAIL) && SANDY_RETAIL
#define ENABLE_REMOTE   0
#else
#define ENABLE_REMOTE   1   // OTA upload + serial log over WiFi (needs WIFI)
#endif
// The echo probe records the room and opens a call for anyone on the LAN who asks, so a dev
// build leaves it out unless it is asked for too (`-DSANDY_ECHO_PROBE=1`).
#if ENABLE_REMOTE && defined(SANDY_ECHO_PROBE) && SANDY_ECHO_PROBE
#define ENABLE_ECHO_PROBE 1
#else
#define ENABLE_ECHO_PROBE 0
#endif
#define ENABLE_PROVISION 1  // needs WIFI: SoftAP setup page when no network answers
// No network this long (at boot, password refused, or a network that worked is gone) raises
// the setup network. Short so the owner can change the Wi-Fi soon; the station keeps trying
// the saved networks the whole time, and the first one back takes the setup network down.
// قصير بطلبه: يقدر يغيّر الواي فاي بعد ٣٠ ثانية، وهي بتضل تحاول تتصل.
#define PROVISION_WINDOW_MS  30000
// On a network that works and reaches nothing (no internet, a sign-in page), this long with
// no word from the server (control link, call, update, a probe) raises it too; the server's next
// answer takes it down. Long: an ordinary internet cut at home would raise it as well.
#define PROVISION_NO_SERVER_MS (10 * 60 * 1000)
#define ENABLE_IR       1   // needs LINK: IR learn + replay over RMT
#define ENABLE_LED      1   // on-board WS2812 status LED
#define ENABLE_RADIO    1   // needs VOICE: a station from the server on her speaker

// The speaker test opens the very I2S port the voice holds (the amp): beside it, it
// failed at boot. It is a bench tool for a board without voice.
#if ENABLE_SPK_TEST && ENABLE_VOICE
#error "ENABLE_SPK_TEST uses the speaker's I2S port the voice holds: turn one of them off"
#endif
// The radio lives in the voice's session manager (its wake word closes it for the call):
// without the voice and the wake word it is simply off.
#define SANDY_RADIO (ENABLE_RADIO && ENABLE_VOICE)

// ─── GPIO Pins (ESP32-S3-DevKitC-1 N16R8) ───
// Do not use: 33-37 octal PSRAM, 0/3/45/46 strapping, 43/44 UART0, 19/20 USB, 48 RGB LED.

// Servo (neck) — SG90 via LEDC PWM
#define PIN_SERVO               16

// Buzzer — LEDC PWM
#define PIN_BUZZER              17

// L298N motor driver
#define PIN_MOTOR_IN1           18
#define PIN_MOTOR_IN2           8
#define PIN_MOTOR_IN3           12
#define PIN_MOTOR_IN4           47

// MAX9814 analog mic for clap detection (ADC1 CH3), separate from the INMP441.
#define PIN_MIC_ADC             4
#define MIC_ADC_CHANNEL         ADC_CHANNEL_3   // GPIO4 = ADC1_CH3 on S3

// TTP223 capacitive touch
#define PIN_TOUCH               14

// HC-SR04 distance sensor. Its echo is as high as its supply: a 5 V one goes through a
// divider (WIRING.md), never straight to the pin.
#define PIN_RANGE_TRIG          13
#define PIN_RANGE_ECHO          15

// WS2812 RGB LED, on-board.
#define PIN_W2812               48

// أرجل بعيدة عن أرجل الإقلاع واليو إس بي: رِجل إقلاع بتخرّب الإقلاع.
#define PIN_IR_TX               21   // IR LED (through a transistor, not direct)
#define PIN_IR_RX               38   // VS1838B / TSOP38238 data

// ST7789 240×240 display over SPI, clear of the reserved pins above.
#define PIN_TFT_MOSI            40
#define PIN_TFT_SCLK            41
#define PIN_TFT_CS              39
#define PIN_TFT_DC              42
#define PIN_TFT_RST             2
#define PIN_TFT_BLK             1    // backlight PWM
#define TFT_WIDTH               240
#define TFT_HEIGHT              240

// ─── LEDC ───
#define LEDC_CH_SERVO           LEDC_CHANNEL_0
#define LEDC_CH_BUZZER          LEDC_CHANNEL_1
#define LEDC_TIMER_SERVO        LEDC_TIMER_0
#define LEDC_TIMER_BUZZER       LEDC_TIMER_1

// ─── Servo ───
#define SERVO_FREQ_HZ           50
#define SERVO_RESOLUTION        LEDC_TIMER_14_BIT
#define SERVO_MIN_US            500             // pulse width at 0°
#define SERVO_MAX_US            2500            // pulse width at 180°
// The neck's travel: past these the head hits the body and the servo stalls.
// Gestures are ±55 at most, so 20..160 keeps them inside. Tune per build.
#define SERVO_SAFE_MIN          20
#define SERVO_SAFE_MAX          160
// Stop pulses after the neck rests: a held servo hums and draws current; gearing holds it.
#define SERVO_RELAX_MS          700
#define SERVO_DEFAULT_POS       90

// ─── Buzzer ───
#define BUZZER_RESOLUTION       LEDC_TIMER_10_BIT
#define BUZZER_VOLUME           512             // 50% of 10-bit

// ─── Motor watchdog ───
#define MOTOR_WATCHDOG_MS       3000

// ─── Mic (clap detection) ───
#define MIC_SAMPLE_PERIOD_MS    5               // 200 Hz
#define MIC_CLAP_THRESHOLD      2200
#define MIC_CLAP_COOLDOWN_MS    1500

// ─── Touch ───
#define TOUCH_DEBOUNCE_MS       80

// ─── The control link (sandy_link.c) ───
#define LINK_START_MS           20000   // after boot
// A beat this often also keeps the server's router from closing an idle socket (55 s).
#define LINK_BEAT_MS            15000
// The server answers every beat: three with no answer and the link is dead.
#define LINK_DEAD_MS            45000
// Events (sandy_events.h): 4 every 5 s stays under the server's 60 a minute.
#define LINK_EVENTS_MS          5000
#define LINK_EVENTS_EACH        4
// Its task's stack, internal: the TLS handshake and every command run on it.
#define LINK_STACK              7168
// The call's uplink. A write that fails tears the socket down on this task: the TLS error path,
// the drop's event and her face, for which the socket's own task needed 6 KB too.
#define VOICE_TX_STACK          6144

// ─── Health (sandy_health.c) ───
// This many crash restarts (panic or watchdog) without a run of HEALTH_STABLE_MS between
// them, and she boots in safe mode: network and updates only, no voice, no body.
#define HEALTH_SAFE_AFTER_CRASHES  3
#define HEALTH_STABLE_MS           (10 * 60 * 1000)
// A brownout (the supply sagged) is neither a crash nor a clean start: it leaves the crash
// count as it is and is counted on its own. This many in a row with no stable run between
// and she says her power is weak (status POWER_LOW), on her face and in the heartbeat.
#define HEALTH_POWER_WEAK_AFTER    2
// Internal RAM this low (free, or the largest block TLS needs) for this long, outside a
// call, and she restarts cleanly; so does a LOW_MEMORY status left standing outside a call.
// These restarts count toward safe mode, so a board that is always short ends there.
#define HEALTH_HEAP_DANGER         (10 * 1024)
#define HEALTH_BLOCK_DANGER        (4 * 1024)
#define HEALTH_LOW_MEM_MS          60000
#define HEALTH_LOW_STATUS_MS       30000
// A task with less stack headroom than this is logged once: one deeper call from overflow.
#define HEALTH_STACK_EDGE          512

// Said as the control link opens. Bump with each flash.
#define SANDY_FW_VERSION "0.13.25"

// The flash script checks this against the board before sending a binary, so one
// built for another board is never written here.
#define SANDY_BOARD_ID "sandy-brain-s3"

// ─── Voice: I2S digital mic (INMP441) ───
#define PIN_I2S_MIC_SCK         5       // BCLK / SCK
#define PIN_I2S_MIC_WS          6       // LRCL / WS
#define PIN_I2S_MIC_SD          7       // DOUT (mic data into the S3)

// ─── Voice: I2S amplifier + speaker (MAX98357) ───
#define PIN_I2S_SPK_BCLK        9       // BCLK
#define PIN_I2S_SPK_LRC         10      // LRC / WS
#define PIN_I2S_SPK_DIN         11      // DIN (data from the S3 into the amp)

// 16 kHz audio in, 24 kHz out.
#define VOICE_IN_RATE           16000
#define VOICE_OUT_RATE          24000
// Output gain ×2^(16-this), applied AFTER the audio front end. Capture stays at
// full headroom: gain there clipped on her own speaker and broke echo cancelling.
#define VOICE_MIC_GAIN_SHIFT    12
// She counts as talking this long after her last audio (barge-in rules apply).
#define VOICE_HALF_DUPLEX_TAIL_MS  400

// ─── Wake word (ESP-SR WakeNet) ───
// Gates the cloud session (model set in sdkconfig.defaults).
// Close the session after this long with no speech (the owner's choice, 12 Dec 2026:
// eight seconds cut him off while he was still thinking).
#define VOICE_SESSION_IDLE_MS      15000
// A call never outlives this, whatever the room says.
#define VOICE_SESSION_MAX_MS       (20 * 60 * 1000)
// A tool the server is running (it says "working") keeps the call open this long at most.
#define VOICE_WORKING_MAX_MS       60000
// Talk going on with no reply from her this long is not a conversation with her.
#define VOICE_NO_REPLY_MS          90000
// Listening mode (the server's {"type":"mode","mode":"listen"}): the server ends it at two
// hours and after ten quiet minutes; these are wider, so the server is the one that decides.
#define VOICE_LISTEN_MAX_MS        (135 * 60 * 1000)
#define VOICE_LISTEN_IDLE_MS       (11 * 60 * 1000)
// No frame at all from the server this long (it pings every 20 s): it is gone, hang up.
#define VOICE_LISTEN_DEAD_MS       60000
// While listening the speech bar is this share of VOICE_NEAR_PCT's, so the other side of his
// conversation is heard (tune in the room, with the server's LISTEN_NEAR_FACTOR).
#define VOICE_LISTEN_NEAR_PCT      50
// Allowed time for a mid-call reconnect (~5 s) before giving up the conversation.
#define VOICE_RECONNECT_GRACE_MS   15000
// Unbroken near speech over her playing this long stops her: long enough that a cough, a
// word to someone else or a burst of her own echo does not (256 ms the longest measured),
// short enough to feel like being heard.
#define VOICE_BARGE_MS             400
// …and only at this share of how loud the caller is (VOICE_NEAR_PCT is for being heard at
// all): the echo cancelling leaves her voice audible at the start of a reply.
#define VOICE_BARGE_PCT            70
// …and not before she has played this long in the call: until then the echo cancelling has
// not learned the room, and her first reply stopped itself.
#define VOICE_BARGE_AFTER_MS       4000
// The detector calls speech over this long after the last word (esp-sr vad_min_noise_ms).
#define VOICE_VAD_END_MS           300
// The mics' high-pass. The Wi-Fi's transmit bursts reach the left mic as a rumble under
// 300 Hz, pulsing with the uplink (measured with scripts/echo_probe.py), which the voice
// detector took for speech; little of a voice's meaning is below this.
#define VOICE_MIC_HPF_HZ           200
// Only the person who said the wake word: during a session, speech counts when it is at
// least this share of how loud the caller is (set by the wake word, then following their
// own speech, so walking away a few metres keeps them). Voices from another room are far
// quieter (the family kept a session open for minutes and became questions).
#define VOICE_NEAR_PCT             30
// Floor for that bar, so a whispered wake word does not open the room.
#define VOICE_NEAR_MIN             600
// Ceiling for that bar. A wake word said loud and close (4195) put it at 1258, and his
// normal speech at the same spot stayed under it for the whole call: nothing was heard.
// 850 is just over the floor: a normal voice near her clears it, another room's voices
// (well under the 600 floor already) still don't, and the follow-the-caller update can then
// bring his level down to his real one.
#define VOICE_NEAR_MAX             850

// Idle this long → MOOD_SLEEPY; any interaction wakes her.
#define FACE_SLEEP_AFTER_MS     (5 * 60 * 1000)

// On the wake word, turn the neck toward the louder mic. Tune with the `ears:` log.
#define VOICE_EARS_SWING           35   // max degrees off center (90)
#define VOICE_EARS_INVERT          1    // set 1 if she turns the wrong way

// On the wake word the loads come one after the other, not together: the tone, then the
// radio, then the neck. The tone is 360 ms (CURIOUS in sandy_buzzer.c) plus its way out.
#define VOICE_WAKE_TONE_MS         450
// The neck waits for the call to open, at most this long.
#define VOICE_TURN_LATEST_MS       5000

// ─── Echo cancellation (inside the audio front end) ───
// How far ahead of its echo the reference is fed: the mic and the amp are paired on their
// own clocks (sandy_voice_ref.c, ref_measure), and the echo cancelling needs the reference to come
// first. Under ~50 ms (the amp's queue). Tune with scripts/echo_probe.py: the echo should sit
// this far after the reference, the same every time.
#define VOICE_REF_LEAD_MS          10

// ─── Her spoken status lines (sandy_say_rules.c, the clips in sandy_clips.h) ───
// A status must stand this long before she says it, so a link that flaps between two
// says neither; and she says the same one at most once in this long.
#define STATUS_SAY_SETTLE_MS  2000
#define STATUS_SAY_GAP_MS     (5 * 60 * 1000)

// ─── Radio (phase six, the server's "mode":"radio" socket) ───
// Its own buffer in PSRAM, about ten seconds: the server sends six ahead.
#define RADIO_STREAM_BYTES   (512 * 1024)
// This much is buffered before it plays, and again after it runs dry.
#define RADIO_PREBUF_BYTES   (VOICE_OUT_RATE * 2)
// From the wake word to the call's end it plays at this share of its level, under her voice.
#define RADIO_DUCK_PCT       15
// A sleep timer's end fades it out over this long.
#define RADIO_SLEEP_FADE_MS  3000
// The board's own cap, for a server that never closed it (the server's is four quiet hours).
#define RADIO_MAX_MS         (255 * 60 * 1000)
// A radio socket with no auth_ok this long is a dropped one.
#define RADIO_AUTH_WAIT_MS   15000
// The wake word does not close the radio while its socket connects, nor this long after its
// auth_ok. That handshake is the only one the wake word listens through (a call's comes after
// its wake word), and on 12 Dec 2026 it woke her four times in a row 0.1 to 0.6 s after
// auth_ok in a quiet room, before any station audio had come. The front end can hand a
// detection over up to 1.6 s late (its 50 chunk buffer), so the hold covers that too.
#define RADIO_WAKE_AFTER_MS  2000
// A call opened over the radio where he then says nothing ends this long after his last word
// (the owner's choice, 9 Dec 2026), and the radio comes back; other calls keep
// VOICE_SESSION_IDLE_MS.
#define RADIO_CALL_IDLE_MS   10000
// A wake word over the playing radio does not close it: the singer's voice from her own
// speaker woke her at the start of songs (16 Dec 2026), and each time the radio closed for an
// empty call and opened again from a fresh connect. The radio goes silent (not closed) this
// long and she listens; his words in it open the call (what he said is kept), none and the
// radio comes back up where it was.
#define RADIO_WAKE_CONFIRM_MS    4000
// This much of his speech in that window, at VOICE_NEAR_MIN or louder, is his call.
#define RADIO_CONFIRM_SPEECH_MS  300
// Counted only from this long after the wake word: the tone is out and the radio is down.
#define RADIO_CONFIRM_SETTLE_MS  600

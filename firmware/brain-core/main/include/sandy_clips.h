#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

// Her spoken status lines, kept in the app image as IMA ADPCM (16 kHz, 4 bits) and
// played at the speaker's 24 kHz. Pure C with no ESP-IDF header, so the host tests
// compile it as it is (tests/test_firmware_status_clips.py).
//
// The pack, made by scripts/make_status_clips.py, little-endian:
//   "SCLP"  u16 version (1)  u16 count  u16 rate (16000)  u16 reserved
//   count × { char name[16] (the status id, NUL padded), u32 offset, u32 length }
//   each clip at its offset: i16 first predictor, u8 step index, u8 reserved, then the
//   samples two to a byte, the low nibble first.
// Offsets count from the start of the pack; length covers the clip's 4-byte head too.

#define CLIPS_MAGIC     "SCLP"
#define CLIPS_VERSION   1
#define CLIPS_RATE      16000
#define CLIPS_NAME_LEN  16
#define CLIPS_HEAD_LEN  12
#define CLIPS_ENTRY_LEN 24
#define CLIP_HEAD_LEN   4

typedef struct {
    int32_t pred;    // the last sample decoded
    int     index;   // into the step table, 0..88
} adpcm_state_t;

// Decodes `nbytes` bytes into 2 × `nbytes` samples.
void adpcm_decode(adpcm_state_t *st, const uint8_t *in, size_t nbytes, int16_t *out);

// One clip being played: the nibbles left, the decoder, and the 16 to 24 kHz step.
typedef struct {
    const uint8_t *p;
    size_t         left;    // bytes of nibbles not yet decoded
    adpcm_state_t  dec;
    int16_t        prev;    // the last 16 kHz sample of the previous pair
} clip_player_t;

// Finds the clip named `name` in the pack and readies `pl` to play it. False when the
// pack is missing, damaged (a bad magic, version or rate, an index or a clip past its
// end) or has no clip of that name: she then stays silent, and the face says it alone.
bool clip_open(const uint8_t *pack, size_t pack_len, const char *name, clip_player_t *pl);

// Up to `max_out` samples at 24 kHz into `out` (max_out a multiple of 3). Returns how
// many; 0 once the clip is done.
int clip_next(clip_player_t *pl, int16_t *out, int max_out);

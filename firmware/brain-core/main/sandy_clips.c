// Status clips: the pack reader, the IMA ADPCM decoder and the 16 to 24 kHz step
// (contract in sandy_clips.h). Everything is read from flash in place: no copy, no heap.

#include "sandy_clips.h"

#include <string.h>

static const int16_t STEP[89] = {
    7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45,
    50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173, 190, 209, 230,
    253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963,
    1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066, 2272, 2499, 2749, 3024, 3327,
    3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487,
    12635, 13899, 15289, 16818, 18500, 20350, 22385, 24623, 27086, 29794, 32767,
};

static const int8_t INDEX_MOVE[16] = {
    -1, -1, -1, -1, 2, 4, 6, 8, -1, -1, -1, -1, 2, 4, 6, 8,
};

static int16_t adpcm_one(adpcm_state_t *st, uint8_t nib) {
    const int step = STEP[st->index];
    int diff = step >> 3;
    if (nib & 4) diff += step;
    if (nib & 2) diff += step >> 1;
    if (nib & 1) diff += step >> 2;
    int32_t p = st->pred + ((nib & 8) ? -diff : diff);
    if (p > 32767) p = 32767;
    if (p < -32768) p = -32768;
    st->pred = p;
    int i = st->index + INDEX_MOVE[nib];
    st->index = i < 0 ? 0 : i > 88 ? 88 : i;
    return (int16_t)p;
}

void adpcm_decode(adpcm_state_t *st, const uint8_t *in, size_t nbytes, int16_t *out) {
    for (size_t i = 0; i < nbytes; i++) {
        *out++ = adpcm_one(st, in[i] & 0x0F);
        *out++ = adpcm_one(st, in[i] >> 4);
    }
}

static uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }
static uint32_t rd32(const uint8_t *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}

bool clip_open(const uint8_t *pack, size_t pack_len, const char *name, clip_player_t *pl) {
    if (!pack || !name || !pl || pack_len < CLIPS_HEAD_LEN) return false;
    if (memcmp(pack, CLIPS_MAGIC, 4) != 0 || rd16(pack + 4) != CLIPS_VERSION ||
        rd16(pack + 8) != CLIPS_RATE) return false;
    const size_t count = rd16(pack + 6);
    if (count > (pack_len - CLIPS_HEAD_LEN) / CLIPS_ENTRY_LEN) return false;
    const size_t name_len = strlen(name);
    if (name_len == 0 || name_len >= CLIPS_NAME_LEN) return false;

    for (size_t i = 0; i < count; i++) {
        const uint8_t *e = pack + CLIPS_HEAD_LEN + i * CLIPS_ENTRY_LEN;
        // The name is the whole field up to its padding: "link" never matches "link_stall".
        if (memcmp(e, name, name_len) != 0 || e[name_len] != '\0') continue;
        const uint32_t off = rd32(e + CLIPS_NAME_LEN), len = rd32(e + CLIPS_NAME_LEN + 4);
        if (len < CLIP_HEAD_LEN || off > pack_len || len > pack_len - off) return false;
        const uint8_t *c = pack + off;
        const uint8_t index = c[2];
        if (index > 88) return false;
        pl->p = c + CLIP_HEAD_LEN;
        pl->left = len - CLIP_HEAD_LEN;
        pl->dec.pred = (int16_t)rd16(c);
        pl->dec.index = index;
        pl->prev = (int16_t)pl->dec.pred;
        return true;
    }
    return false;
}

int clip_next(clip_player_t *pl, int16_t *out, int max_out) {
    // Each byte is two 16 kHz samples, which make three at 24 kHz. Linear steps between
    // them, one sample late so nothing has to be read ahead: a status line does not need
    // a better filter, and the amp is already band-limited for her voice.
    int n = 0;
    while (pl->left && n + 3 <= max_out) {
        int16_t x[2];
        adpcm_decode(&pl->dec, pl->p, 1, x);
        pl->p++;
        pl->left--;
        out[n++] = pl->prev;
        out[n++] = (int16_t)(((int32_t)pl->prev + 2 * (int32_t)x[0]) / 3);
        out[n++] = (int16_t)((2 * (int32_t)x[0] + (int32_t)x[1]) / 3);
        pl->prev = x[1];
    }
    return n;
}

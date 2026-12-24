// A stream buffer whose bytes are in PSRAM and whose control block is in internal RAM.
//
// FreeRTOS takes a stream buffer's own spinlock, which lives in its control block, on every
// send and receive, and reads the block's fields with interrupts off.
// xStreamBufferCreateWithCaps(MALLOC_CAP_SPIRAM) put that block in PSRAM too: a PSRAM access
// with interrupts off on one core while the other writes flash stalls, and the interrupt
// watchdog restarts her (sandy_voice_ref.c, s_ref_ring). The bytes themselves are copied with
// interrupts on. xStreamBufferReset is not used on these: it fills the whole buffer with
// interrupts off (FreeRTOS's assert fill); read it empty instead.
#pragma once

#include <stddef.h>
#include <stdint.h>

#include "esp_heap_caps.h"
#include "freertos/FreeRTOS.h"
#include "freertos/stream_buffer.h"

// `ctl` must be a static (internal RAM) that lives as long as the buffer. NULL: no memory.
static inline StreamBufferHandle_t psram_stream_new(size_t bytes, StaticStreamBuffer_t *ctl)
{
    uint8_t *store = heap_caps_malloc(bytes, MALLOC_CAP_SPIRAM);
    if (!store) return NULL;
    StreamBufferHandle_t sb = xStreamBufferCreateStatic(bytes, 1, store, ctl);
    if (!sb) heap_caps_free(store);
    return sb;
}

static inline void psram_stream_free(StreamBufferHandle_t sb)
{
    if (!sb) return;
    uint8_t *store = NULL;
    StaticStreamBuffer_t *ctl = NULL;
    const bool got = xStreamBufferGetStaticBuffers(sb, &store, &ctl) == pdTRUE;
    vStreamBufferDelete(sb);
    if (got) heap_caps_free(store);
}

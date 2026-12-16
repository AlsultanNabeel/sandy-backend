// Owner's text or picture on the display (see sandy_screen.h).
// LVGL isn't thread-safe: callers set state under a mutex, and only
// screen_lvgl_tick() (on the LVGL task) draws.

#include "config.h"
#if ENABLE_FACE

#include "sandy_screen.h"
#include "sandy_screen_text.h"
#include <stdio.h>
#include <string.h>
#include "esp_log.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "cJSON.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"
#include "lvgl.h"
#if ENABLE_VOICE
#include "sandy_voice.h"
#endif

static const char *TAG = "screen";

#define IMG_BYTES   (SCREEN_W * SCREEN_H * 2)   // RGB565
#define MAX_CHUNKS  64
#define TEXT_MAX    256

// ── State written by callers, read by the LVGL task ──
static SemaphoreHandle_t s_lock;

static char     s_text[TEXT_MAX];
static bool     s_want_text;
static bool     s_want_image;
static bool     s_want_dismiss;
static bool     s_want_qr;
static char     s_qr_payload[128];
static lv_obj_t *s_qr;          // built on first use
static lv_obj_t *s_qr_caption;
static bool     s_dirty;
static bool     s_showing;
static bool     s_want_card;
// Moves with everything put on or taken off the screen (screen_shown).
static volatile uint32_t s_shown_seq;

// ── Text size ──
// LVGL's only Arabic font is 16 px; the other sizes are generated (main/fonts).
LV_FONT_DECLARE(sandy_font_ar_24);
LV_FONT_DECLARE(sandy_font_ar_32);
// A card's big number: digits , . - % and the shekel sign only (main/fonts/README.md).
LV_FONT_DECLARE(sandy_font_digits_64);

static sandy_screen_size_t s_size = SCREEN_SIZE_MEDIUM;

static const lv_font_t *font_for(sandy_screen_size_t size) {
    switch (size) {
    case SCREEN_SIZE_LARGE:  return &sandy_font_ar_32;
    case SCREEN_SIZE_MEDIUM: return &sandy_font_ar_24;
    case SCREEN_SIZE_SMALL:
    default:
#if LV_FONT_DEJAVU_16_PERSIAN_HEBREW
        // With LV_USE_BIDI and LV_USE_ARABIC_PERSIAN_CHARS, LVGL joins letters RTL.
        return &lv_font_dejavu_16_persian_hebrew;
#else
        return &sandy_font_ar_24;
#endif
    }
}

// PSRAM, allocated on first transfer and kept (avoids fragmentation).
static uint8_t *s_img;        // what LVGL draws
// Received separately and swapped in whole, so a failed transfer never corrupts the shown one.
static uint8_t *s_img_rx;
static size_t   s_rx_bytes;   // bytes of it actually received
static int      s_expect_chunks;
// من القطعة الأولى، مش بالقسمة.
static size_t   s_chunk_size;
static uint32_t s_have_mask[(MAX_CHUNKS + 31) / 32];
static int      s_have_count;

// ── LVGL objects, touched only on the LVGL task ──
static lv_obj_t     *s_panel;
static lv_obj_t     *s_label;
static lv_obj_t     *s_img_obj;
static lv_img_dsc_t  s_img_dsc;

// ── A card (screen_show_card) ──
// Sizes are the server's (face_cards.py) in characters, kept here in UTF-8 bytes (four a
// character at most), so a card the server let through is never cut on the board.
#define CARD_HOLD_MS    15000
#define CARD_ROWS       5
#define CARD_TITLE_B    (24 * 4 + 1)
#define CARD_VALUE_B    (12 * 4 + 1)
#define CARD_UNIT_B     (8 * 4 + 1)
#define CARD_CELL_B     (32 * 4 + 1)   // a list line is two cells long
typedef enum { CARD_NUMBER = 0, CARD_TABLE, CARD_LIST } card_kind_t;
typedef struct {
    card_kind_t kind;
    char title[CARD_TITLE_B];
    char value[CARD_VALUE_B];
    char unit[CARD_UNIT_B];
    int  rows;
    char cell[CARD_ROWS][2][CARD_CELL_B];
} card_t;
static card_t   s_card;                   // under s_lock
static volatile bool    s_card_on;        // a card is what's shown
static volatile int64_t s_card_until;     // esp_timer us it comes down at
static volatile bool    s_card_in_call;   // shown on a call: comes down when the call ends
static lv_obj_t *s_card_title;
static lv_obj_t *s_card_value;
static lv_obj_t *s_card_unit;
static lv_obj_t *s_card_cell[CARD_ROWS][2];

// ── Helpers ──

static bool lock(void) {
    return s_lock && xSemaphoreTake(s_lock, pdMS_TO_TICKS(50)) == pdTRUE;
}

static void unlock(void) {
    if (s_lock) xSemaphoreGive(s_lock);
}

static bool chunk_seen(int seq) {
    return (s_have_mask[seq / 32] >> (seq % 32)) & 1u;
}

static void chunk_mark(int seq) {
    s_have_mask[seq / 32] |= 1u << (seq % 32);
}

// ── Called by sandy_face, on the LVGL task ──

void screen_lvgl_build(lv_obj_t *parent) {
    s_lock = xSemaphoreCreateMutex();

    s_panel = lv_obj_create(parent);
    lv_obj_set_size(s_panel, TFT_WIDTH, TFT_HEIGHT);
    lv_obj_set_pos(s_panel, 0, 0);
    lv_obj_set_style_bg_color(s_panel, lv_color_black(), 0);
    lv_obj_set_style_bg_opa(s_panel, LV_OPA_COVER, 0);
    lv_obj_set_style_border_width(s_panel, 0, 0);
    lv_obj_set_style_pad_all(s_panel, 0, 0);
    lv_obj_set_style_radius(s_panel, 0, 0);
    lv_obj_clear_flag(s_panel, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_add_flag(s_panel, LV_OBJ_FLAG_HIDDEN);

    s_img_obj = lv_img_create(s_panel);
    lv_obj_center(s_img_obj);
    lv_obj_add_flag(s_img_obj, LV_OBJ_FLAG_HIDDEN);

    s_label = lv_label_create(s_panel);
    lv_obj_set_width(s_label, TFT_WIDTH - 24);
    lv_label_set_long_mode(s_label, LV_LABEL_LONG_WRAP);
    lv_obj_set_style_text_align(s_label, LV_TEXT_ALIGN_CENTER, 0);
    lv_obj_set_style_text_color(s_label, lv_color_white(), 0);
    lv_obj_set_style_text_font(s_label, font_for(s_size), 0);
    lv_obj_center(s_label);
    lv_obj_add_flag(s_label, LV_OBJ_FLAG_HIDDEN);

    ESP_LOGI(TAG, "ready");
}

void screen_set_size(sandy_screen_size_t size) {
    if (size < SCREEN_SIZE_SMALL || size > SCREEN_SIZE_LARGE) return;
    if (!lock()) return;
    s_size = size;
    // Redraw only if a line is up; don't hide the face to show a size change.
    if (s_showing) { s_want_text = true; s_dirty = true; }
    unlock();
    ESP_LOGI(TAG, "text size = %d", (int)size);
}

sandy_screen_size_t screen_size_from_name(const char *name) {
    if (!name) return SCREEN_SIZE_MEDIUM;
    if (!strcmp(name, "small"))  return SCREEN_SIZE_SMALL;
    if (!strcmp(name, "large"))  return SCREEN_SIZE_LARGE;
    return SCREEN_SIZE_MEDIUM;
}

static bool in_call(void) {
#if ENABLE_VOICE
    return voice_session_is_active();
#else
    return false;
#endif
}

// True for a byte that starts an Arabic letter (U+0600..U+06FF in UTF-8).
static bool has_arabic(const char *t) {
    for (; *t; t++) {
        unsigned char c = (unsigned char)*t;
        if (c >= 0xD8 && c <= 0xDB) return true;
    }
    return false;
}

// The big font has only these; any other character takes the 32 px Arabic font.
static bool digits_only(const char *t) {
    for (; *t; t++) {
        if (strchr("0123456789,.-% ", *t)) continue;
        if (!strncmp(t, "\xE2\x82\xAA", 3)) { t += 2; continue; }   // the shekel sign
        return false;
    }
    return true;
}

static lv_obj_t *card_label(const lv_font_t *font, int w) {
    lv_obj_t *l = lv_label_create(s_panel);
    lv_obj_set_width(l, w);
    lv_label_set_long_mode(l, LV_LABEL_LONG_DOT);
    lv_obj_set_style_text_color(l, lv_color_white(), 0);
    lv_obj_set_style_text_font(l, font, 0);
    lv_obj_add_flag(l, LV_OBJ_FLAG_HIDDEN);
    return l;
}

static void card_hide(void) {
    if (!s_card_title) return;
    lv_obj_add_flag(s_card_title, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_card_value, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_card_unit, LV_OBJ_FLAG_HIDDEN);
    for (int i = 0; i < CARD_ROWS; i++) {
        lv_obj_add_flag(s_card_cell[i][0], LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_card_cell[i][1], LV_OBJ_FLAG_HIDDEN);
    }
}

static void card_put(lv_obj_t *l, const char *text, lv_text_align_t align, int x, int y) {
    lv_label_set_text(l, text);
    lv_obj_set_style_text_align(l, align, 0);
    lv_obj_set_style_base_dir(l, has_arabic(text) ? LV_BASE_DIR_RTL : LV_BASE_DIR_LTR, 0);
    lv_obj_set_pos(l, x, y);
    lv_obj_clear_flag(l, LV_OBJ_FLAG_HIDDEN);
}

// Title on top, then the number (its unit under it), the table or the list. A card with
// Arabic in it reads right to left: a table's first cell is on the right.
static void card_draw(void) {
    if (!s_card_title) {
        s_card_title = card_label(&sandy_font_ar_24, TFT_WIDTH - 16);
        s_card_value = card_label(&sandy_font_digits_64, TFT_WIDTH - 16);
        s_card_unit  = card_label(&sandy_font_ar_24, TFT_WIDTH - 16);
        for (int i = 0; i < CARD_ROWS; i++) {
            s_card_cell[i][0] = card_label(&sandy_font_ar_24, TFT_WIDTH - 16);
            s_card_cell[i][1] = card_label(&sandy_font_ar_24, (TFT_WIDTH - 24) / 2);
        }
    }
    card_hide();
    lv_obj_add_flag(s_label, LV_OBJ_FLAG_HIDDEN);
    lv_obj_add_flag(s_img_obj, LV_OBJ_FLAG_HIDDEN);
    const card_t *c = &s_card;
    const int top = c->title[0] ? 52 : 14;
    if (c->title[0]) card_put(s_card_title, c->title, LV_TEXT_ALIGN_CENTER, 8, 12);

    if (c->kind == CARD_NUMBER) {
        lv_obj_set_style_text_font(s_card_value,
            digits_only(c->value) ? &sandy_font_digits_64 : &sandy_font_ar_32, 0);
        card_put(s_card_value, c->value, LV_TEXT_ALIGN_CENTER, 8, top + 30);
        if (c->unit[0]) card_put(s_card_unit, c->unit, LV_TEXT_ALIGN_CENTER, 8, top + 110);
    } else {
        bool rtl = has_arabic(c->title);
        for (int i = 0; i < c->rows && !rtl; i++)
            rtl = has_arabic(c->cell[i][0]) || has_arabic(c->cell[i][1]);
        const int half = (TFT_WIDTH - 24) / 2;
        const lv_text_align_t near = rtl ? LV_TEXT_ALIGN_RIGHT : LV_TEXT_ALIGN_LEFT;
        const lv_text_align_t far  = rtl ? LV_TEXT_ALIGN_LEFT : LV_TEXT_ALIGN_RIGHT;
        for (int i = 0; i < c->rows; i++) {
            const int y = top + i * 36;
            if (c->kind == CARD_LIST) {
                lv_obj_set_width(s_card_cell[i][0], TFT_WIDTH - 16);
                card_put(s_card_cell[i][0], c->cell[i][0], near, 8, y);
                continue;
            }
            // The row's first cell on the reading side, the second on the other.
            lv_obj_set_width(s_card_cell[i][0], half);
            card_put(s_card_cell[i][0], c->cell[i][0], near, rtl ? 16 + half : 8, y);
            card_put(s_card_cell[i][1], c->cell[i][1], far, rtl ? 8 : 16 + half, y);
        }
    }
    lv_obj_clear_flag(s_panel, LV_OBJ_FLAG_HIDDEN);
}

void screen_lvgl_tick(void) {
    if (!s_panel) return;
    // A card comes down by itself: after CARD_HOLD_MS, or when the call it came on ends.
    if (s_card_on && (esp_timer_get_time() >= s_card_until || (s_card_in_call && !in_call()))) {
        s_card_on = false;
        screen_dismiss();
    }
    if (!s_dirty) return;
    if (!lock()) return;

    bool want_text    = s_want_text;
    bool want_image   = s_want_image;
    bool want_dismiss = s_want_dismiss;
    bool want_qr      = s_want_qr;
    bool want_card    = s_want_card;
    s_want_text = s_want_image = s_want_dismiss = s_want_qr = s_want_card = false;
    s_dirty = false;
    // Anything else put up takes the card down.
    if (want_dismiss || want_text || want_image || want_qr) card_hide();

    // A QR stays only while it is what's shown.
    if ((want_dismiss || want_text || want_image || want_card) && s_qr) {
        lv_obj_add_flag(s_qr, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_qr_caption, LV_OBJ_FLAG_HIDDEN);
    }
#if LV_USE_QRCODE
    if (want_qr) {
        if (!s_qr) {
            s_qr = lv_qrcode_create(s_panel, 170, lv_color_black(), lv_color_white());
            // White quiet zone, or phones won't read it.
            lv_obj_set_style_border_color(s_qr, lv_color_white(), 0);
            lv_obj_set_style_border_width(s_qr, 8, 0);
            lv_obj_align(s_qr, LV_ALIGN_TOP_MID, 0, 14);
            s_qr_caption = lv_label_create(s_panel);
            lv_obj_set_width(s_qr_caption, TFT_WIDTH - 16);
            lv_obj_set_style_text_align(s_qr_caption, LV_TEXT_ALIGN_CENTER, 0);
            lv_obj_set_style_text_color(s_qr_caption, lv_color_white(), 0);
            lv_obj_align(s_qr_caption, LV_ALIGN_BOTTOM_MID, 0, -10);
        }
        lv_qrcode_update(s_qr, s_qr_payload, strlen(s_qr_payload));
        lv_label_set_text(s_qr_caption, s_text);
        lv_obj_clear_flag(s_qr, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_qr_caption, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_label, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_img_obj, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_panel, LV_OBJ_FLAG_HIDDEN);
        s_showing = true;
    }
#else
    if (want_qr) want_text = true;   // no QR widget: caption only
#endif

    if (want_card) {
        card_draw();
        s_showing = true;
    }

    if (want_dismiss) {
        lv_obj_add_flag(s_panel, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_label, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_img_obj, LV_OBJ_FLAG_HIDDEN);
        s_showing = false;
        unlock();
        ESP_LOGI(TAG, "dismissed — face is back");
        return;
    }

    if (want_text) {
        lv_obj_set_style_text_font(s_label, font_for(s_size), 0);
        lv_label_set_text(s_label, s_text);
        lv_obj_center(s_label);
        lv_obj_clear_flag(s_label, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_img_obj, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_panel, LV_OBJ_FLAG_HIDDEN);
        s_showing = true;
    }

    if (want_image && s_img) {
        s_img_dsc.header.always_zero = 0;
        s_img_dsc.header.w  = SCREEN_W;
        s_img_dsc.header.h  = SCREEN_H;
        s_img_dsc.header.cf = LV_IMG_CF_TRUE_COLOR;
        s_img_dsc.data_size = IMG_BYTES;
        s_img_dsc.data      = s_img;
        lv_img_set_src(s_img_obj, &s_img_dsc);
        lv_obj_center(s_img_obj);
        lv_obj_clear_flag(s_img_obj, LV_OBJ_FLAG_HIDDEN);
        lv_obj_add_flag(s_label, LV_OBJ_FLAG_HIDDEN);
        lv_obj_clear_flag(s_panel, LV_OBJ_FLAG_HIDDEN);
        // Invalidate the cache or the old picture stays.
        lv_img_cache_invalidate_src(&s_img_dsc);
        lv_obj_invalidate(s_img_obj);
        s_showing = true;
    }

    unlock();
}

// ── Called from anywhere ──

void screen_show_text(const char *text) {
    if (!text || !*text) { screen_dismiss(); return; }
    if (!lock()) return;
    strncpy(s_text, text, sizeof(s_text) - 1);
    s_text[sizeof(s_text) - 1] = '\0';
    screen_text_western_digits(s_text);
    s_want_text  = true;
    s_want_image = false;
    s_want_card  = false;
    s_card_on    = false;
    s_dirty      = true;
    s_shown_seq++;
    unlock();
    ESP_LOGI(TAG, "text queued (%d chars)", (int)strlen(s_text));
}

void screen_show_qr(const char *payload, const char *caption) {
    if (!payload || !*payload) return;
    if (!lock()) return;
    snprintf(s_qr_payload, sizeof(s_qr_payload), "%s", payload);
    snprintf(s_text, sizeof(s_text), "%s", caption ? caption : "");
    s_want_qr    = true;
    s_want_text  = false;
    s_want_image = false;
    s_want_card  = false;
    s_card_on    = false;
    s_dirty      = true;
    s_shown_seq++;
    unlock();
}

void screen_dismiss(void) {
    if (!lock()) return;
    s_want_dismiss = true;
    s_want_text = s_want_image = s_want_card = false;
    s_card_on = false;
    s_dirty = true;
    s_shown_seq++;
    unlock();
}

// Copies a string field, cut at a whole UTF-8 character if it is longer than the slot.
static void card_copy(char *dst, size_t cap, const cJSON *item) {
    dst[0] = '\0';
    if (!cJSON_IsString(item) || !item->valuestring) return;
    size_t n = strlen(item->valuestring);
    if (n >= cap) {
        n = cap - 1;
        while (n > 0 && ((unsigned char)item->valuestring[n] & 0xC0) == 0x80) n--;
    }
    memcpy(dst, item->valuestring, n);
    dst[n] = '\0';
    screen_text_western_digits(dst);
}

// Reads the card into `c`; false if it is not one this board draws.
static bool card_parse(const cJSON *root, card_t *c) {
    const cJSON *kind = cJSON_GetObjectItemCaseSensitive(root, "kind");
    if (!cJSON_IsString(kind) || !kind->valuestring) return false;
    if (!strcmp(kind->valuestring, "number"))     c->kind = CARD_NUMBER;
    else if (!strcmp(kind->valuestring, "table")) c->kind = CARD_TABLE;
    else if (!strcmp(kind->valuestring, "list"))  c->kind = CARD_LIST;
    else return false;
    card_copy(c->title, sizeof(c->title), cJSON_GetObjectItemCaseSensitive(root, "title"));
    card_copy(c->value, sizeof(c->value), cJSON_GetObjectItemCaseSensitive(root, "value"));
    card_copy(c->unit, sizeof(c->unit), cJSON_GetObjectItemCaseSensitive(root, "unit"));
    c->rows = 0;
    if (c->kind == CARD_NUMBER) return c->value[0] != '\0';
    const cJSON *rows = cJSON_GetObjectItemCaseSensitive(root, "rows");
    if (!cJSON_IsArray(rows)) return false;
    const cJSON *row;
    cJSON_ArrayForEach(row, rows) {
        if (c->rows >= CARD_ROWS) break;
        if (c->kind == CARD_LIST) {
            card_copy(c->cell[c->rows][0], CARD_CELL_B, row);
            c->cell[c->rows][1][0] = '\0';
        } else {
            if (!cJSON_IsArray(row) || cJSON_GetArraySize(row) != 2) return false;
            card_copy(c->cell[c->rows][0], CARD_CELL_B, cJSON_GetArrayItem(row, 0));
            card_copy(c->cell[c->rows][1], CARD_CELL_B, cJSON_GetArrayItem(row, 1));
        }
        c->rows++;
    }
    return c->rows > 0;
}

bool screen_show_card(const char *json) {
    if (!json) return false;
    cJSON *root = cJSON_Parse(json);   // broker input: anything malformed is refused whole
    if (!root) { ESP_LOGW(TAG, "card refused: not JSON"); return false; }
    if (!lock()) { cJSON_Delete(root); return false; }
    // Read into a spare first, so a refused card leaves the shown one whole.
    static card_t next;
    bool ok = card_parse(root, &next);
    if (ok) {
        s_card         = next;
        s_want_card    = true;
        s_want_text    = s_want_image = s_want_qr = s_want_dismiss = false;
        s_dirty        = true;
        s_card_on      = true;
        s_card_until   = esp_timer_get_time() + (int64_t)CARD_HOLD_MS * 1000;
        s_card_in_call = in_call();
        s_shown_seq++;
    }
    unlock();
    cJSON_Delete(root);
    if (!ok) ESP_LOGW(TAG, "card refused: not a number, table or list this board draws");
    return ok;
}

uint32_t screen_shown(void) {
    return s_shown_seq;
}

bool screen_image_begin(int total_chunks) {
    if (total_chunks < 1 || total_chunks > MAX_CHUNKS) {
        ESP_LOGW(TAG, "refused: %d chunks is outside 1..%d", total_chunks, MAX_CHUNKS);
        return false;
    }
    if (!lock()) return false;

    if (!s_img_rx) {
        // PSRAM, never internal (voice needs it).
        s_img_rx = heap_caps_malloc(IMG_BYTES, MALLOC_CAP_SPIRAM);
        if (!s_img_rx) {
            unlock();
            ESP_LOGE(TAG, "no PSRAM for a %d-byte image", IMG_BYTES);
            return false;
        }
    }
    memset(s_have_mask, 0, sizeof(s_have_mask));
    s_rx_bytes      = 0;
    s_have_count    = 0;
    s_chunk_size    = 0;      // تتحدّد من القطعة الأولى
    s_expect_chunks = total_chunks;
    unlock();
    ESP_LOGI(TAG, "image incoming, %d chunks", total_chunks);
    return true;
}

void screen_image_chunk(int seq, const uint8_t *data, size_t len) {
    if (!data || len == 0) return;
    if (!lock()) return;

    // Untrusted broker input: refuse misfitting pieces, never trim.
    if (!s_img_rx || s_expect_chunks <= 0) { unlock(); return; }
    if (seq < 0 || seq >= s_expect_chunks) { unlock(); return; }
    if (chunk_seen(seq)) { unlock(); return; }

    // مقاس القطعة من `len` تبع القطعة الأولى، مش `IMG_BYTES / عدد القطع`: القسمة
    // بتختلف عن مقاس الخادم والفرق بيتراكم لشرائط مزحلقة.
    if (seq == 0) s_chunk_size = len;
    if (s_chunk_size == 0) { unlock(); return; }
    // Only the last piece may be shorter.
    if (seq < s_expect_chunks - 1 && len != s_chunk_size) {
        ESP_LOGW(TAG, "chunk %d is %u bytes, the first was %u — refused",
                 seq, (unsigned)len, (unsigned)s_chunk_size);
        unlock();
        return;
    }

    size_t offset = (size_t)seq * s_chunk_size;
    if (offset >= IMG_BYTES || len > IMG_BYTES - offset) {
        ESP_LOGW(TAG, "chunk %d does not fit the picture — refused", seq);
        unlock();
        return;
    }

    memcpy(s_img_rx + offset, data, len);
    chunk_mark(seq);
    s_have_count++;
    s_rx_bytes += len;
    unlock();
}

bool screen_image_end(void) {
    if (!lock()) return false;
    // Check bytes too, not only the count.
    bool complete = (s_expect_chunks > 0 && s_have_count >= s_expect_chunks &&
                     s_rx_bytes == IMG_BYTES);
    if (complete) {
        uint8_t *shown = s_img;   // swap: the new picture goes on screen whole,
        s_img = s_img_rx;         // and the old buffer takes the next one
        s_img_rx = shown;
        s_want_image   = true;
        s_want_text    = false;
        s_want_card    = false;
        s_card_on      = false;
        s_want_dismiss = false;
        s_dirty        = true;
        s_shown_seq++;
    }
    int have = s_have_count, want = s_expect_chunks;
    size_t bytes = s_rx_bytes;
    s_expect_chunks = 0;
    unlock();

    if (!complete) {
        ESP_LOGW(TAG, "image incomplete — %d of %d chunks, %u of %d bytes; nothing drawn",
                 have, want, (unsigned)bytes, IMG_BYTES);
        return false;
    }
    ESP_LOGI(TAG, "image complete (%d chunks)", have);
    return true;
}

#else  // !ENABLE_FACE

#include "sandy_screen.h"

// No display: what other parts show on it (setup QR, pairing code) has nowhere to go.
void screen_show_text(const char *text) { (void)text; }
void screen_show_qr(const char *payload, const char *caption) { (void)payload; (void)caption; }
void screen_dismiss(void) {}
bool screen_show_card(const char *json) { (void)json; return false; }

#endif // ENABLE_FACE

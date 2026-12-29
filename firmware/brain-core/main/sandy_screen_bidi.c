// The order LVGL draws numbers in beside Arabic. LVGL 8.3 keeps digits in their order inside a
// line that runs right to left, but not what stands between them: 7:45 came out as 45:7, 29/12
// as 12/29 and 50% as %50. A number written with such signs is one number here: LVGL lays the
// line out with a digit in each sign's place, then the signs go back where it put them.
//
// The linker sends LVGL's own calls through here (--wrap, CMakeLists.txt), so every text on the
// screen gets it. Runs in the LVGL task, a line at a time.

#include "lvgl.h"

void __real__lv_bidi_process_paragraph(const char *in, char *out, uint32_t len, lv_base_dir_t base,
                                       uint16_t *order, uint16_t letters);
void __wrap__lv_bidi_process_paragraph(const char *in, char *out, uint32_t len, lv_base_dir_t base,
                                       uint16_t *order, uint16_t letters);

#define PHONE_DIGITS 7

static bool digit(char c) { return c >= '0' && c <= '9'; }

// The groups of digits a space apart around `at` are one phone number, «010 1234 5678», and not a
// list, «10 20 30»: it starts with a zero and is long.
static bool phone(const char *s, uint32_t len, uint32_t at) {
    while (at > 0 && (digit(s[at - 1]) || (s[at - 1] == ' ' && at > 1 && digit(s[at - 2])))) at--;
    int digits = 0;
    if (s[at] != '0') return false;
    for (; at < len && (digit(s[at]) || (s[at] == ' ' && at + 1 < len && digit(s[at + 1]))); at++) {
        digits += digit(s[at]);
    }
    return digits >= PHONE_DIGITS;
}

// Whether the sign at `i` is a part of the number it touches: a time, a date, a range, a phone
// number, a percentage, a price.
static bool in_number(const char *s, uint32_t len, uint32_t i) {
    if (i == 0 || !digit(s[i - 1])) return false;
    if (s[i] == '%' || s[i] == '$') return true;
    if (i + 1 >= len || !digit(s[i + 1])) return false;
    return s[i] == ':' || s[i] == '/' || s[i] == '-' || (s[i] == ' ' && phone(s, len, i));
}

void __wrap__lv_bidi_process_paragraph(const char *in, char *out, uint32_t len, lv_base_dir_t base,
                                       uint16_t *order, uint16_t letters) {
    uint32_t i = 0, n = 0;
    bool any = false;
    for (; i < len && in[i]; i++) {
        any |= in_number(in, len, i);
        n += (in[i] & 0xC0) != 0x80;
    }
    // One block: the line with its signs as digits, the sign each letter was, the drawn order.
    char *text = any ? lv_mem_alloc(n * sizeof(uint16_t) + len + 1 + n) : NULL;
    if (text == NULL) {   // nothing to do, or no memory: as LVGL has it
        __real__lv_bidi_process_paragraph(in, out, len, base, order, letters);
        return;
    }
    uint16_t *const drawn = (uint16_t *)text;
    char *const line = text + n * sizeof(uint16_t), *const sign = line + len + 1;
    uint32_t letter = 0;
    for (i = 0; i < len; i++) {
        const bool part = in_number(in, len, i);
        line[i] = part ? '0' : in[i];
        if ((in[i] & 0xC0) != 0x80 && letter < n) sign[letter++] = part ? in[i] : 0;
    }
    line[len] = '\0';
    __real__lv_bidi_process_paragraph(line, out, len, base, drawn, (uint16_t)n);
    letter = 0;
    for (i = 0; out && i < len && letter < n; i++) {
        if ((out[i] & 0xC0) == 0x80) continue;
        const uint16_t from = drawn[letter++] & 0x7FFF;   // the high bit is its direction
        if (from < n && sign[from]) out[i] = sign[from];
    }
    for (i = 0; order && i < letters && i < n; i++) order[i] = drawn[i];
    lv_mem_free(text);
}

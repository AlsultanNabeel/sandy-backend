// Text fixes before the screen draws it (see sandy_screen_text.h).

#include "sandy_screen_text.h"

void screen_text_western_digits(char *s) {
    if (!s) return;
    char *out = s;
    for (const char *in = s; *in; ) {
        const unsigned char a = (unsigned char)in[0];
        const unsigned char b = (unsigned char)in[1];
        if (a == 0xD9 && b >= 0xA0 && b <= 0xA9) {          // U+0660..U+0669
            *out++ = (char)('0' + (b - 0xA0));
            in += 2;
        } else if (a == 0xDB && b >= 0xB0 && b <= 0xB9) {   // U+06F0..U+06F9
            *out++ = (char)('0' + (b - 0xB0));
            in += 2;
        } else {
            *out++ = *in++;
        }
    }
    *out = '\0';
}

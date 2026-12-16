#pragma once

// Rewrites the Arabic-Indic digits in `s` (U+0660..U+0669, U+06F0..U+06F9, two UTF-8 bytes
// each) as 0-9, in place. LVGL 8.3 takes them for right-to-left letters and draws a number
// backwards («١٠:٣٠» as «٠٣:٠١»); 0-9 stay left to right inside Arabic text. Pure C, so the
// host's tests call it.
void screen_text_western_digits(char *s);

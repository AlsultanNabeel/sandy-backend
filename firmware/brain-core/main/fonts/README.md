# Sandy's Arabic fonts

These files are generated, not written by hand. Don't edit them; generate them again.

## Why they exist

LVGL ships one built-in Arabic font at one size, 16 px. The owner asked for a text-size
control on the screen, and there was no honest way to give it: a "size" that changes the
number and not the text is worse than no option. So the same typeface is generated at two
more sizes.

## Generating them again

    npm i lv_font_conv@1.5.2
    R="0x20-0x7F,0x600-0x6FF,0xFE70-0xFEFF"
    for sz in 24 32; do
      npx lv_font_conv --font /usr/share/fonts/truetype/dejavu/DejaVuSans.ttf --range "$R" --size $sz \
        --bpp 4 --format lvgl --no-compress --lv-include lvgl.h \
        -o sandy_font_ar_${sz}.c
    done

## The big digits font

`sandy_font_digits_64.c` is the big number on a face card (`screen_show_card`): digits,
comma, dot, minus, % and ₪ only, so it stays small.

    npx lv_font_conv --font DejaVuSans.ttf --range "0x20,0x25,0x2C-0x2E,0x30-0x39,0x20AA" \
      --size 64 --bpp 4 --format lvgl --no-compress --lv-include lvgl.h \
      -o sandy_font_digits_64.c

## About the ranges

`0x600-0x6FF` is the Arabic letters, and `0xFE70-0xFEFF` is presentation forms B, which
LVGL uses when it joins letters. Presentation forms A (`0xFB50-0xFDFF`) are left out on
purpose: six hundred ligature glyphs LVGL never uses, which more than doubled both files.

# Sandy brain: wiring map

Board: **ESP32-S3-DevKitC-1 / N16R8**. Every GPIO below comes from
`main/include/config.h`. That file is the source of truth; this is the
human-readable copy for when the robot gets taken apart.

Only the parts whose `ENABLE_*` flag is `1` are actually wired right now.

## Currently enabled

| Part | Pin on the part | GPIO | Power |
|---|---|---|---|
| ST7789 display | MOSI / SDA | 40 | 3V3 |
| | SCLK / SCL | 41 | |
| | CS | 39 | |
| | DC | 42 | |
| | RST | 2 | |
| | BLK (backlight) | 1 | |
| INMP441 mic ×2 | SCK | 5 | 3V3 |
| | WS / LRCL | 6 | |
| | SD (data out) | 7 | |
| | L/R, **left mic** | tie to GND | |
| | L/R, **right mic** | tie to 3V3 | |
| MAX98357A amp | BCLK | 9 | **5V** |
| | LRC / WS | 10 | |
| | DIN | 11 | |
| | SD (shutdown) | leave floating / pull to VIN | |
| SG90 servo (neck) | signal | 16 | **5V** |
| Passive piezo buzzer | one leg | 17 | other leg → **GND** |
| IR LED (transmit) | via a transistor, not direct | 21 | |
| IR receiver (VS1838B / TSOP38238) | data | 38 | |
| HC-SR04 distance sensor (optional) | Trig | 13 | see below |
| | Echo | 15 | |
| WS2812 RGB LED | | 48 | on-board, nothing to wire |

**Check the board revision.** On the DevKitC-1 v1.0 the RGB LED is on GPIO 48. On v1.1
it moved to GPIO 38, which is the IR receiver's pin here. On a v1.1 board the two clash,
so read the revision printed on the board before wiring the receiver.

Both INMP441s share SCK/WS/SD on one I2S bus. The **only** difference between
them is the L/R pin: grounded = left slot, tied to 3V3 = right slot. Get this
wrong and both mics land in the same slot: the other slot reads a constant
noise floor, and sound-direction stops working.

### Distance sensor (HC-SR04), optional

The board looks for it at boot. With none it stays as it was; with one, the app shows
a switch for it, off until it is turned on. Then she wakes and greets with her face when somebody
comes within about 70 cm (`main/sandy_range.c`), silently.

The sensor's Echo pin is as high as its supply, and the ESP32-S3's pins take **3.3 V at most**.
So it depends on which kind it is:

| Kind | VCC | GND | Trig | Echo |
|---|---|---|---|---|
| Works from 3 V (marked HC-SR04P, RCWL-1601 or "3-5.5V") | 3V3 | GND | GPIO 13 | GPIO 15, directly |
| 5 V only (a plain HC-SR04) | 5V | GND | GPIO 13 | through the divider below |

The divider, for the 5 V kind: Echo to a **1 kΩ** resistor, its other end to GPIO 15; from GPIO 15
a **2 kΩ** resistor (or two of 1 kΩ in a row) to GND. That leaves 3.3 V at the pin. If the kind is
not sure, use the divider with 5 V. Wire it with the power off, and face it the way the screen faces.

## Disabled, nothing wired

`ENABLE_MOTORS`, `ENABLE_TOUCH`, `ENABLE_MIC` (MAX9814 clap mic) and
`ENABLE_SPK_TEST` are all `0`. Their pins are reserved in
`config.h` but no part hangs off them:

| Part | GPIO |
|---|---|
| L298N motor driver | 18, 8, 12, 47 |
| MAX9814 clap mic | 4 (ADC1 CH3) |
| TTP223 touch | 14 |

## Do not use

| GPIO | Why |
|---|---|
| 33 to 37 | Octal PSRAM on the N16R8 |
| 0, 3, 45, 46 | Strapping pins |
| 43, 44 | UART0 console (TX/RX) |
| 19, 20 | Native USB D− / D+ |

## Power

Feed the board through the **UART** USB-C port with a **USB-A to USB-C** cable.
The board has no USB-C CC resistors, so a C-to-C cable from a laptop or a C
charger negotiates nothing and delivers no usable current. It measures a few
hundred millivolts and nothing boots.

The servo and the amp are the two current spikes on the 5V rail. If boots get
flaky, a 1000µF electrolytic across 5V/GND (stripe leg to GND) absorbs them.

### Buzzer: two legs, not three

The part here is a **passive piezo**: two legs, one to GPIO 17 and one to GND.
There is no VCC pin and it does not want one.

That distinction decides what she can do with it. A three-pin *active* buzzer
module has its own oscillator and answers every command with the same one note,
however you drive it. A passive piezo has no oscillator, so the pitch is whatever
frequency you feed it, which is why the driver here uses LEDC PWM and can play
actual melodies rather than beep.

If a note sounds thin, a 100 Ω resistor in series tames the current without
changing the pitch. Not required.

## Building and flashing

A plain `idf.py build` is the **sale build**: no LAN upload, no LAN log, and the
placeholder `secrets.example.h`. The owner's dev build is opt-in and lives in its own
folder:

```
. ~/.espressif/tools/activate_idf_v6.0.1.sh
cd firmware/brain-core
idf.py -B build-dev -DSANDY_DEV=1 build
python3 ../../scripts/publish_firmware.py --flash-lan <robot-ip>
```

The dev build's `POST /update` takes only an image signed with the release key (headers
`X-Sandy-Version`, `X-Sandy-Signature`, the same signature the OTA pull checks), so
`--flash-lan` asks for the signing key's password. A robot still on a firmware from
before this takes the old unsigned `curl --data-binary @build-dev/sandy-brain-s3.bin
http://<robot-ip>/update` once. Releases for every robot: `idf.py -B build-retail
-DSANDY_RETAIL=1 build`, then `scripts/publish_firmware.py`.

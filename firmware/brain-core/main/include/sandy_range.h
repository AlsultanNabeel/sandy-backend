#pragma once
#include <stdbool.h>
#include "esp_err.h"

// The distance sensor (HC-SR04): when somebody comes near she wakes and greets with her face,
// with no sound, and no microphone opens. Optional: a board without one finds that out at boot,
// declares nothing and stays exactly as it was.

// Looks for the sensor (a third of a second at most) and starts watching if it answers.
esp_err_t range_init(void);
// Whether a sensor answered at boot: only then is `near` one of her parts.
bool      range_fitted(void);

// The owner's switch (`near` on/off), kept over restarts. Off until he turns it on.
void      range_set_on(bool on);
bool      range_is_on(void);

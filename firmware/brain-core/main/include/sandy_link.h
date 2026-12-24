#pragma once
#include <stdbool.h>
#include "esp_err.h"

// The control link: one small websocket to the server (`/robot`), open the whole time and
// apart from the call's and the radio's. Commands come in on it (sandy_commands.h); her acks,
// heartbeat, events and caught IR codes go out. The contract is ARCHITECTURE_MAP §4.5.

// Starts its task. ESP_ERR_INVALID_STATE when she has no identity to open it with.
esp_err_t link_start(void);

// A remote's code she caught, queued for the server. Any task; copied. False when the link is
// down or nobody paired her.
bool link_send_ir(const char *code);

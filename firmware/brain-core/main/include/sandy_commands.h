#pragma once
#include <stdbool.h>

// What the server asks of her: one channel, one text value (sandy_link.c brings them).

// Says once whether she took the command.
typedef void (*command_ack_t)(bool ok);

// Runs one command and calls `ack` exactly once: after it ran, or, for the two that take the
// link down (`factory_reset`, `wifi`), once their signature is checked and before they act.
// `limited`: nobody paired her, so only `pair_code` and `factory_reset` run. From the link's
// task; nothing here waits long.
void commands_run(const char *out, const char *val, bool limited, command_ack_t ack);

// Her parts and what she can do, as JSON arrays, for the link's opening message.
const char *commands_outputs_json(void);
const char *commands_capabilities_json(void);

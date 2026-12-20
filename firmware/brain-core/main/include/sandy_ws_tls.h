#pragma once
#include <stddef.h>
#include "esp_transport.h"

// The voice socket's transport for a wss:// address: the library's own chain (TLS, then
// WebSocket) with one turn lock around every call into the TLS session.
//
// Why: with CONFIG_ESP_WS_CLIENT_SEPARATE_TX_LOCK the client task reads while our uplink
// writes, on the same mbedTLS session, and a session can't be used by two tasks at once
// (read error -0x7180 here, H26 "bad TLS record" at Heroku, the call drops). One client
// lock instead makes the mic wait seconds behind her audio. This lock is held only inside
// one TLS read or write, never while waiting for data, and a waiting write goes before the
// next read.
//
// Returns the WebSocket transport for esp_websocket_client_config_t.ext_transport, and in
// *list the transports to free with esp_transport_list_destroy() after the client is
// destroyed. NULL for any other address (no TLS, nothing to lock): the client builds its own.
esp_transport_handle_t ws_tls_transport_new(const char *uri, esp_transport_list_handle_t *list);

// What the voice socket's TLS calls did since it opened or was last reported, in a few words
// for the event a dropped link leaves: the longest a read held the session and a write waited
// for it (ms), and the last call that failed, how long it took and what it returned, e.g.
// "hold 6200 wait 4010 turn_wait 12000 ms r 0". Counts again from zero after each report.
int ws_tls_report(char *out, size_t cap);

#pragma once
#include "esp_err.h"
#include <stdbool.h>

esp_err_t ota_init(void);

// Signed OTA pull: first check a minute after boot, then every six hours.
void      ota_updates_start(void);
// Check now (MQTT "ota" command); only signed manifest releases are installed. `force`
// (the owner pressed «update now») skips the weak-signal wait for this check only; a call,
// an image on trial and the signature still stop it.
void      ota_check_now(bool force);

// True when `sig_hex` is the owner's ECDSA P-256 signature (fw_pubkey.pem) over
// "sandy-fw|<version>|<size>|<sha_hex>": the OTA pull and the dev build's LAN upload both ask.
bool      ota_release_signed(const char *version, long size, const char *sha_hex,
                             const char *sig_hex);

// Rollback: a new image boots PENDING_VERIFY and is confirmed once Wi-Fi associates
// (still rescuable over the air), not on cloud reachability or full init. Call after remote_init().
void      ota_start_health_watch(void);


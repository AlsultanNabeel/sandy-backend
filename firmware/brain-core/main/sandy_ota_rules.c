#include "sandy_ota_rules.h"
#include <stdlib.h>

int version_cmp(const char *a, const char *b) {
    for (int part = 0; part < 8; part++) {
        char *ea, *eb;
        long x = strtol(a, &ea, 10), y = strtol(b, &eb, 10);
        if (x != y) return x < y ? -1 : 1;
        a = (*ea == '.') ? ea + 1 : ea;
        b = (*eb == '.') ? eb + 1 : eb;
        if ((ea == a && eb == b) || (!*a && !*b)) break;
    }
    return 0;
}

void ota_strike(ota_strikes_t *s, bool power_cut) {
    uint8_t *n = power_cut ? &s->power_cuts : &s->failed;
    if (*n < UINT8_MAX) (*n)++;
}

bool ota_buried(const ota_strikes_t *s) {
    return s->failed >= OTA_FAILED_MAX || s->power_cuts >= OTA_POWER_CUTS_MAX;
}

trial_t ota_trial(const trial_look_t *l, const trial_limits_t *t) {
    const bool stable = l->connected && l->up_ms >= t->stable_ms;
    if (l->call) return TRIAL_WAIT;   // never a flash write or a restart in his sentence
    // The radio can play for hours: the server's answer on its own socket is the same proof.
    if (l->radio) return stable && l->heard ? TRIAL_CONFIRM : TRIAL_WAIT;
    if (!l->ever_up && !l->connected && l->trial_ms > t->network_ms) return TRIAL_NO_NETWORK;
    if (l->trial_ms > t->network_ms + t->stable_ms + t->server_ms) return TRIAL_NO_SERVER;
    return stable ? TRIAL_ASK : TRIAL_WAIT;
}

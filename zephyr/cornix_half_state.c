/* SPDX-License-Identifier: MIT */
#include <string.h>
#include <cornix/half_state.h>

void cornix_half_model_init(struct cornix_half_model *model, uint32_t cookie) {
    memset(model, 0, sizeof(*model));
    model->cookie = cookie != 0 ? cookie : 1;
}

bool cornix_half_model_link(struct cornix_half_model *model, uint8_t source, bool connected) {
    if (source >= CORNIX_HALF_COUNT || model->sources[source].connected == connected) {
        return false;
    }

    struct cornix_half_source *half = &model->sources[source];
    half->connected = connected;
    half->battery_known = false;
    half->battery = 0;
    half->low = false;
    /* Never carry a role or percentage into a different link session. */
    half->role = CORNIX_HALF_UNKNOWN;
    /* Disconnect only invalidates that source (connected=false). Keep the
     * remaining peer's session valid; a new connection advances the cookie
     * and the role query refreshes every connected peer. */
    if (connected && ++model->cookie == 0) {
        ++model->cookie;
    }
    return true;
}

bool cornix_half_model_role(struct cornix_half_model *model, uint8_t source, uint32_t cookie,
                           uint8_t role) {
    if (source >= CORNIX_HALF_COUNT || !model->sources[source].connected ||
        cookie == 0 || cookie != model->cookie ||
        (role != CORNIX_HALF_LEFT && role != CORNIX_HALF_RIGHT)) {
        return false;
    }

    struct cornix_half_source *half = &model->sources[source];
    bool changed = half->role != (enum cornix_half_role)role;
    half->role = (enum cornix_half_role)role;
    return changed;
}

bool cornix_half_model_battery(struct cornix_half_model *model, uint8_t source, uint8_t level) {
    if (source >= CORNIX_HALF_COUNT || !model->sources[source].connected || level > 100) {
        return false;
    }

    struct cornix_half_source *half = &model->sources[source];
    bool low = half->battery_known && half->low ? level < CORNIX_BATTERY_RECOVERED
                                               : level <= CORNIX_BATTERY_LOW;
    bool changed = !half->battery_known || half->battery != level || half->low != low;
    half->battery_known = true; /* An actual BAS value of zero is valid, not "offline". */
    half->battery = level;
    half->low = low;
    return changed;
}

bool cornix_half_model_battery_session(struct cornix_half_model *model, uint8_t source,
                                       uint32_t cookie, uint8_t level) {
    if (cookie == 0 || cookie != model->cookie) {
        return false;
    }
    return cornix_half_model_battery(model, source, level);
}

bool cornix_half_model_needs_role(const struct cornix_half_model *model) {
    for (unsigned int i = 0; i < CORNIX_HALF_COUNT; i++) {
        if (model->sources[i].connected && model->sources[i].role == CORNIX_HALF_UNKNOWN) {
            return true;
        }
    }
    return false;
}

void cornix_half_model_view(const struct cornix_half_model *model,
                            struct cornix_half_view rows[CORNIX_HALF_COUNT]) {
    bool unidentified_peer = cornix_half_model_needs_role(model);
    for (unsigned int row = 0; row < CORNIX_HALF_COUNT; row++) {
        enum cornix_half_role role = (enum cornix_half_role)(row + 1);
        unsigned int active_matches = 0;
        const struct cornix_half_source *active = NULL;
        rows[row] = (struct cornix_half_view){.state = CORNIX_HALF_UNIDENTIFIED};

        for (unsigned int source = 0; source < CORNIX_HALF_COUNT; source++) {
            const struct cornix_half_source *half = &model->sources[source];
            if (!half->connected || half->role != role) {
                continue;
            }
            active_matches++;
            active = half;
        }

        if (active_matches > 1) {
            rows[row].state = CORNIX_HALF_CONFLICT;
        } else if (active_matches == 1) {
            rows[row].state = active->battery_known ? CORNIX_HALF_READY : CORNIX_HALF_WAIT_BATTERY;
            rows[row].battery = active->battery;
            rows[row].low = active->battery_known && active->low;
        } else if (!unidentified_peer) {
            /* An unidentified connected peer could be this half. Do not guess. */
            rows[row].state = CORNIX_HALF_OFFLINE;
        }
    }
}

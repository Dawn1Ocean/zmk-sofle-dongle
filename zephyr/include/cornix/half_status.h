/* SPDX-License-Identifier: MIT */
#pragma once

#include <cornix/half_state.h>
#include <zmk/event_manager.h>

struct cornix_half_status_changed {
    uint8_t unused;
};
ZMK_EVENT_DECLARE(cornix_half_status_changed);

struct cornix_half_status_snapshot {
    struct cornix_half_view halves[CORNIX_HALF_COUNT];
    bool dongle_battery_known;
    uint8_t dongle_battery;
};

/* Called only by the checked Central BLE patch, never by key-processing code. */
/* Returns a nonzero token for this slot's current link, or zero when disconnected. */
uint32_t cornix_half_status_link(uint8_t source, bool connected);
/* A successful relay CCC subscription on the current, encrypted connection. */
void cornix_half_status_relay_ready(uint8_t source, uint32_t link_cookie);
void cornix_half_status_battery(uint8_t source, uint8_t level);
void cornix_half_status_snapshot(struct cornix_half_status_snapshot *snapshot);

/* SPDX-License-Identifier: MIT */
#pragma once

#include <stdbool.h>
#include <stdint.h>

#define CORNIX_HALF_COUNT 2
#define CORNIX_BATTERY_LOW 15
#define CORNIX_BATTERY_RECOVERED 18
#define CORNIX_ROLE_PROTOCOL_VERSION 1
#define CORNIX_ROLE_QUERY_NAME "chq"
#define CORNIX_ROLE_REPLY_NAME "chr"
#define CORNIX_BATTERY_REPORT_NAME "chb"
#define CORNIX_ROLE_QUERY_SIZE 5
#define CORNIX_ROLE_REPLY_SIZE 6
#define CORNIX_BATTERY_REPORT_SIZE 6
#define CORNIX_ROLE_QUERY_ATTEMPTS 6

enum cornix_half_role {
    CORNIX_HALF_UNKNOWN = 0,
    CORNIX_HALF_LEFT = 1,
    CORNIX_HALF_RIGHT = 2,
};

enum cornix_half_view_state {
    CORNIX_HALF_UNIDENTIFIED = 0,
    CORNIX_HALF_WAIT_BATTERY,
    CORNIX_HALF_READY,
    CORNIX_HALF_OFFLINE,
    CORNIX_HALF_CONFLICT,
};

struct cornix_half_source {
    bool connected;
    enum cornix_half_role role;
    bool battery_known;
    bool low;
    uint8_t battery;
};

struct cornix_half_model {
    uint32_t cookie;
    struct cornix_half_source sources[CORNIX_HALF_COUNT];
};

struct cornix_half_view {
    enum cornix_half_view_state state;
    uint8_t battery;
    bool low;
};

void cornix_half_model_init(struct cornix_half_model *model, uint32_t cookie);
bool cornix_half_model_link(struct cornix_half_model *model, uint8_t source, bool connected);
bool cornix_half_model_role(struct cornix_half_model *model, uint8_t source, uint32_t cookie,
                           uint8_t role);
bool cornix_half_model_battery(struct cornix_half_model *model, uint8_t source, uint8_t level);
bool cornix_half_model_battery_session(struct cornix_half_model *model, uint8_t source,
                                       uint32_t cookie, uint8_t level);
/* Called only after a peripheral has completed a successful local sensor sample. */
void cornix_half_status_local_battery_sample(uint8_t level);
bool cornix_half_model_needs_role(const struct cornix_half_model *model);
void cornix_half_model_view(const struct cornix_half_model *model,
                            struct cornix_half_view rows[CORNIX_HALF_COUNT]);

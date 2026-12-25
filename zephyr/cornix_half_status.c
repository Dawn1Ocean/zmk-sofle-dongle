/* SPDX-License-Identifier: MIT */
/* Connection-time role and measured battery reports use the authenticated split relay. */
#include <errno.h>
#include <string.h>
#include <zephyr/kernel.h>
#include <zephyr/init.h>
#include <zephyr/sys/byteorder.h>
#include <zmk/event_manager.h>
#include <zmk/workqueue.h>
#include <zmk/split/transport/types.h>
#include <cornix/half_status.h>

BUILD_ASSERT(IS_ENABLED(CONFIG_ZMK_SPLIT_RELAY_EVENT), "Cornix half status requires split relay");
BUILD_ASSERT(CONFIG_ZMK_SPLIT_RELAY_EVENT_TYPE_NAME_LEN >= 3, "Role tag must fit");
BUILD_ASSERT(CONFIG_ZMK_SPLIT_RELAY_EVENT_DATA_LEN >= CORNIX_ROLE_REPLY_SIZE, "Role payload must fit");
BUILD_ASSERT(CONFIG_ZMK_SPLIT_RELAY_EVENT_DATA_LEN >= CORNIX_BATTERY_REPORT_SIZE, "Battery payload must fit");

#if IS_ENABLED(CONFIG_ZMK_SPLIT_ROLE_CENTRAL)

#include <zephyr/random/random.h>
#include <zmk/split/central.h>
#include <zmk/events/battery_state_changed.h>

BUILD_ASSERT(ZMK_SPLIT_BLE_PERIPHERAL_COUNT == CORNIX_HALF_COUNT,
             "This status layout expects the two Sofle halves");

ZMK_EVENT_IMPL(cornix_half_status_changed);

static struct k_spinlock status_lock;
static struct cornix_half_model model = {.cookie = 1};
static uint8_t query_attempts;
static uint32_t query_cookie;
/* Ready is edge-triggered once per link. A queued recovery also carries the
 * current session cookie, so disconnects/slot reuse cannot revive old work. */
static bool relay_ready[CORNIX_HALF_COUNT];
static uint32_t link_cookie[CORNIX_HALF_COUNT];
static uint32_t recovery_cookie[CORNIX_HALF_COUNT];
static bool dongle_battery_known;
static uint8_t dongle_battery;

static void publish_status(struct k_work *work) {
    raise_cornix_half_status_changed((struct cornix_half_status_changed){0});
}
static K_WORK_DEFINE(publish_work, publish_status);

static void request_roles(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(query_work, request_roles);

static void restart_queries(struct k_work *work) {
    k_spinlock_key_t key = k_spin_lock(&status_lock);
    query_cookie = model.cookie;
    query_attempts = 0;
    bool pending = cornix_half_model_needs_role(&model);
    k_spin_unlock(&status_lock, key);
    if (pending) {
        k_work_reschedule_for_queue(zmk_workqueue_lowprio_work_q(), &query_work, K_SECONDS(1));
    }
}
static K_WORK_DEFINE(query_restart_work, restart_queries);

static void recover_queries(struct k_work *work) {
    k_spinlock_key_t key = k_spin_lock(&status_lock);
    bool pending = false;
    for (unsigned int source = 0; source < CORNIX_HALF_COUNT; source++) {
        if (recovery_cookie[source] == model.cookie && relay_ready[source] &&
            model.sources[source].connected &&
            model.sources[source].role == CORNIX_HALF_UNKNOWN) {
            pending = true;
        }
        recovery_cookie[source] = 0;
    }
    /* A link restart or another ready peer may already have started a round. */
    bool restart = pending && query_cookie == model.cookie &&
                   query_attempts >= CORNIX_ROLE_QUERY_ATTEMPTS;
    if (restart) {
        query_attempts = 0;
    }
    k_spin_unlock(&status_lock, key);
    if (restart) {
        k_work_reschedule_for_queue(zmk_workqueue_lowprio_work_q(), &query_work, K_SECONDS(1));
    }
}
static K_WORK_DEFINE(query_recovery_work, recover_queries);

void cornix_half_status_relay_ready(uint8_t source, uint32_t cookie) {
    k_spinlock_key_t key = k_spin_lock(&status_lock);
    if (source >= CORNIX_HALF_COUNT || !model.sources[source].connected || cookie == 0 ||
        cookie != link_cookie[source] || relay_ready[source]) {
        k_spin_unlock(&status_lock, key);
        return;
    }
    relay_ready[source] = true;
    /* Capture eligibility at the actual ready event, not when queued work
     * eventually runs. Early ready must leave the original backoff untouched. */
    bool recover = model.sources[source].role == CORNIX_HALF_UNKNOWN &&
                   query_cookie == model.cookie &&
                   query_attempts >= CORNIX_ROLE_QUERY_ATTEMPTS;
    if (recover) {
        recovery_cookie[source] = model.cookie;
    }
    k_spin_unlock(&status_lock, key);
    if (recover) {
        k_work_submit_to_queue(zmk_workqueue_lowprio_work_q(), &query_recovery_work);
    }
}

static void publish(void) {
    k_work_submit_to_queue(zmk_workqueue_lowprio_work_q(), &publish_work);
}

uint32_t cornix_half_status_link(uint8_t source, bool connected) {
    k_spinlock_key_t key = k_spin_lock(&status_lock);
    bool changed = cornix_half_model_link(&model, source, connected);
    if (changed) {
        relay_ready[source] = false;
        link_cookie[source] = connected ? model.cookie : 0;
        recovery_cookie[source] = 0;
    }
    uint32_t cookie = source < CORNIX_HALF_COUNT ? link_cookie[source] : 0;
    k_spin_unlock(&status_lock, key);
    if (!changed) {
        return cookie;
    }

    publish();
    /* Serialize all timer operations on this queue. A stale callback cannot cancel
     * or replace a newer connection's first query. No timer operations in BT callbacks. */
    k_work_submit_to_queue(zmk_workqueue_lowprio_work_q(), &query_restart_work);
    return cookie;
}

void cornix_half_status_snapshot(struct cornix_half_status_snapshot *snapshot) {
    k_spinlock_key_t key = k_spin_lock(&status_lock);
    cornix_half_model_view(&model, snapshot->halves);
    snapshot->dongle_battery_known = dongle_battery_known;
    snapshot->dongle_battery = dongle_battery;
    k_spin_unlock(&status_lock, key);
}

static void request_roles(struct k_work *work) {
    k_spinlock_key_t key = k_spin_lock(&status_lock);
    if (query_cookie != model.cookie || !cornix_half_model_needs_role(&model) ||
        query_attempts >= CORNIX_ROLE_QUERY_ATTEMPTS) {
        k_spin_unlock(&status_lock, key);
        return;
    }
    uint32_t cookie = model.cookie;
    query_attempts++;
    k_spin_unlock(&status_lock, key);

    struct zmk_split_relay_event_payload payload = {0};
    memcpy(payload.event_type, CORNIX_ROLE_QUERY_NAME, sizeof(CORNIX_ROLE_QUERY_NAME) - 1);
    payload.header.event_type_size = sizeof(CORNIX_ROLE_QUERY_NAME) - 1;
    payload.header.event_data_size = CORNIX_ROLE_QUERY_SIZE;
    payload.event_data[0] = CORNIX_ROLE_PROTOCOL_VERSION;
    sys_put_le32(cookie, &payload.event_data[1]);
    /* This runs in low-priority work, never inside a key or Bluetooth callback. */
    (void)zmk_split_central_send_relay_event(&payload);

    key = k_spin_lock(&status_lock);
    bool retry = model.cookie == cookie && cornix_half_model_needs_role(&model) &&
                 query_attempts < CORNIX_ROLE_QUERY_ATTEMPTS;
    uint32_t delay_seconds = 1U << query_attempts;
    k_spin_unlock(&status_lock, key);
    if (retry) {
        k_work_reschedule_for_queue(zmk_workqueue_lowprio_work_q(), &query_work,
                                    K_SECONDS(delay_seconds));
    }
}

static int role_reply_listener(const zmk_event_t *eh) {
    const struct zmk_relay_event_received *ev = as_zmk_relay_event_received(eh);
    if (ev == NULL || strcmp(ev->event_name, CORNIX_ROLE_REPLY_NAME) != 0) {
        return ZMK_EV_EVENT_BUBBLE;
    }
    if (ev->event_data_size != CORNIX_ROLE_REPLY_SIZE ||
        ev->event_data[0] != CORNIX_ROLE_PROTOCOL_VERSION) {
        return ZMK_EV_EVENT_HANDLED;
    }

    k_spinlock_key_t key = k_spin_lock(&status_lock);
    bool changed = cornix_half_model_role(&model, ev->source, sys_get_le32(&ev->event_data[2]),
                                         ev->event_data[1]);
    k_spin_unlock(&status_lock, key);
    if (changed) {
        publish();
    }
    return ZMK_EV_EVENT_HANDLED;
}
ZMK_LISTENER(cornix_role_reply, role_reply_listener);
ZMK_SUBSCRIPTION(cornix_role_reply, zmk_relay_event_received);

static int battery_report_listener(const zmk_event_t *eh) {
    const struct zmk_relay_event_received *ev = as_zmk_relay_event_received(eh);
    if (ev == NULL || strcmp(ev->event_name, CORNIX_BATTERY_REPORT_NAME) != 0) {
        return ZMK_EV_EVENT_BUBBLE;
    }
    if (ev->event_data_size != CORNIX_BATTERY_REPORT_SIZE ||
        ev->event_data[0] != CORNIX_ROLE_PROTOCOL_VERSION || ev->event_data[5] > 100) {
        return ZMK_EV_EVENT_HANDLED;
    }

    k_spinlock_key_t key = k_spin_lock(&status_lock);
    bool changed = cornix_half_model_battery_session(
        &model, ev->source, sys_get_le32(&ev->event_data[1]), ev->event_data[5]);
    k_spin_unlock(&status_lock, key);
    if (changed) {
        publish();
    }
    return ZMK_EV_EVENT_HANDLED;
}
ZMK_LISTENER(cornix_battery_report, battery_report_listener);
ZMK_SUBSCRIPTION(cornix_battery_report, zmk_relay_event_received);

static int local_battery_listener(const zmk_event_t *eh) {
    const struct zmk_battery_state_changed *ev = as_zmk_battery_state_changed(eh);
    if (ev == NULL || ev->state_of_charge > 100) {
        return ZMK_EV_EVENT_BUBBLE;
    }
    k_spinlock_key_t key = k_spin_lock(&status_lock);
    bool changed = !dongle_battery_known || dongle_battery != ev->state_of_charge;
    dongle_battery_known = true;
    dongle_battery = ev->state_of_charge;
    k_spin_unlock(&status_lock, key);
    if (changed) {
        publish();
    }
    return ZMK_EV_EVENT_BUBBLE;
}
ZMK_LISTENER(cornix_local_battery, local_battery_listener);
ZMK_SUBSCRIPTION(cornix_local_battery, zmk_battery_state_changed);

static int cornix_status_init(void) {
    /* Session cookie prevents an old queued role reply from labeling a new connection. */
    uint32_t initial_cookie = sys_rand32_get();
    k_spinlock_key_t key = k_spin_lock(&status_lock);
    model.cookie = initial_cookie;
    if (model.cookie == 0) {
        model.cookie = 1;
    }
    k_spin_unlock(&status_lock, key);
    return 0;
}
SYS_INIT(cornix_status_init, APPLICATION, CONFIG_KERNEL_INIT_PRIORITY_DEFAULT);

#else /* Sofle peripheral: reply only to a connection-time query. */

#include <zmk/split/peripheral.h>

#if IS_ENABLED(CONFIG_SHIELD_EYELASH_SOFLE_PERIPHERAL_LEFT)
#define LOCAL_HALF_ROLE CORNIX_HALF_LEFT
#elif IS_ENABLED(CONFIG_SHIELD_EYELASH_SOFLE_PERIPHERAL_RIGHT)
#define LOCAL_HALF_ROLE CORNIX_HALF_RIGHT
#else
#error "Sofle half status requires an explicit left/right shield"
#endif

static struct k_spinlock reply_lock;
static uint32_t reply_cookie;
static bool battery_known;
static uint8_t battery_level;

static void send_battery_report(struct k_work *work) {
    k_spinlock_key_t key = k_spin_lock(&reply_lock);
    uint32_t cookie = reply_cookie;
    bool known = battery_known;
    uint8_t level = battery_level;
    k_spin_unlock(&reply_lock, key);
    if (cookie == 0 || !known) {
        return;
    }
    struct zmk_split_transport_peripheral_event report = {
        .type = ZMK_SPLIT_TRANSPORT_PERIPHERAL_EVENT_TYPE_RELAY_EVENT,
    };
    memcpy(report.data.relay_event.event_type, CORNIX_BATTERY_REPORT_NAME,
           sizeof(CORNIX_BATTERY_REPORT_NAME) - 1);
    report.data.relay_event.header.event_type_size = sizeof(CORNIX_BATTERY_REPORT_NAME) - 1;
    report.data.relay_event.header.event_data_size = CORNIX_BATTERY_REPORT_SIZE;
    report.data.relay_event.event_data[0] = CORNIX_ROLE_PROTOCOL_VERSION;
    sys_put_le32(cookie, &report.data.relay_event.event_data[1]);
    report.data.relay_event.event_data[5] = level;
    (void)zmk_split_peripheral_report_event(&report);
}
static K_WORK_DEFINE(battery_report_work, send_battery_report);

void cornix_half_status_local_battery_sample(uint8_t level) {
    if (level > 100) {
        return;
    }
    k_spinlock_key_t key = k_spin_lock(&reply_lock);
    bool changed = !battery_known || battery_level != level;
    battery_known = true;
    battery_level = level;
    bool report = changed && reply_cookie != 0;
    k_spin_unlock(&reply_lock, key);
    if (report) {
        k_work_submit_to_queue(zmk_workqueue_lowprio_work_q(), &battery_report_work);
    }
}

static void send_role_reply(struct k_work *work) {
    k_spinlock_key_t key = k_spin_lock(&reply_lock);
    uint32_t cookie = reply_cookie;
    k_spin_unlock(&reply_lock, key);
    if (cookie == 0) {
        return;
    }
    struct zmk_split_transport_peripheral_event reply = {
        .type = ZMK_SPLIT_TRANSPORT_PERIPHERAL_EVENT_TYPE_RELAY_EVENT,
    };
    memcpy(reply.data.relay_event.event_type, CORNIX_ROLE_REPLY_NAME,
           sizeof(CORNIX_ROLE_REPLY_NAME) - 1);
    reply.data.relay_event.header.event_type_size = sizeof(CORNIX_ROLE_REPLY_NAME) - 1;
    reply.data.relay_event.header.event_data_size = CORNIX_ROLE_REPLY_SIZE;
    reply.data.relay_event.event_data[0] = CORNIX_ROLE_PROTOCOL_VERSION;
    reply.data.relay_event.event_data[1] = LOCAL_HALF_ROLE;
    sys_put_le32(cookie, &reply.data.relay_event.event_data[2]);
    (void)zmk_split_peripheral_report_event(&reply);
}
static K_WORK_DEFINE(reply_work, send_role_reply);

static int role_query_listener(const zmk_event_t *eh) {
    const struct zmk_relay_event_received *ev = as_zmk_relay_event_received(eh);
    if (ev == NULL || strcmp(ev->event_name, CORNIX_ROLE_QUERY_NAME) != 0) {
        return ZMK_EV_EVENT_BUBBLE;
    }
    if (ev->event_data_size == CORNIX_ROLE_QUERY_SIZE &&
        ev->event_data[0] == CORNIX_ROLE_PROTOCOL_VERSION) {
        k_spinlock_key_t key = k_spin_lock(&reply_lock);
        reply_cookie = sys_get_le32(&ev->event_data[1]);
        bool battery_ready = battery_known;
        k_spin_unlock(&reply_lock, key);
        if (reply_cookie != 0) {
            k_work_submit_to_queue(zmk_workqueue_lowprio_work_q(), &reply_work);
            if (battery_ready) {
                k_work_submit_to_queue(zmk_workqueue_lowprio_work_q(), &battery_report_work);
            }
        }
    }
    return ZMK_EV_EVENT_HANDLED;
}
ZMK_LISTENER(cornix_role_query, role_query_listener);
ZMK_SUBSCRIPTION(cornix_role_query, zmk_relay_event_received);

#endif

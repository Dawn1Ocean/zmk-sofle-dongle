"""Check actual identity scheduling and the pinned relay-subscription hooks.

Run with --central-source pointing to pinned app/src/split/bluetooth/central.c.
The upstream source is a read-only fixture, not vendored in this repository.
"""

import argparse
from hashlib import sha1, sha256
import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("half_status_patch", ROOT / "zephyr/patch_half_status.py")
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)
CENTRAL_SHA256 = "a91e3d27c72c1a213e957e33b21cca82db18984ca35a2a8c983b06cfbdfeaaef"
CENTRAL_GIT_BLOB = "cdaf41d0cf7d2744e7b2d316a14b92a02cfc4019"


def function(source, name):
    start = source.index("static void " + name + "(")
    brace = source.index("{", start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


def without_includes(source):
    return re.sub(r"^#(?:include[^\n]*|pragma once)\n", "", source, flags=re.MULTILINE)


STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <stddef.h>

#define CONFIG_ZMK_SPLIT_ROLE_CENTRAL 1
#define CONFIG_ZMK_SPLIT_RELAY_EVENT 1
#define CONFIG_ZMK_SPLIT_RELAY_EVENT_TYPE_NAME_LEN 4
#define CONFIG_ZMK_SPLIT_RELAY_EVENT_DATA_LEN 128
#define ZMK_SPLIT_BLE_PERIPHERAL_COUNT 2
#define IS_ENABLED(value) (value)
#define BUILD_ASSERT(value, message) _Static_assert(value, message)
#define K_SECONDS(value) ((value) * 1000U)
#define ZMK_EV_EVENT_BUBBLE 0
#define ZMK_EV_EVENT_HANDLED 1
#define ZMK_EVENT_DECLARE(name)
#define ZMK_EVENT_IMPL(name)
#define ZMK_SUBSCRIPTION(name, event)
#define ZMK_LISTENER(name, callback) \
    static const void *listener_##name __attribute__((unused)) = (const void *)&callback
#define SYS_INIT(callback, level, priority) \
    static const void *init_##callback __attribute__((unused)) = (const void *)&callback
#define LOG_DBG(...)

struct k_work { void (*handler)(struct k_work *); bool queued; };
struct k_work_q { int unused; };
struct k_work_delayable { struct k_work work; bool scheduled; uint32_t due; };
struct k_spinlock { int locked; };
typedef int k_spinlock_key_t;
#define K_WORK_DEFINE(name, callback) struct k_work name = {.handler = callback}
#define K_WORK_DELAYABLE_DEFINE(name, callback) \
    struct k_work_delayable name = {.work = {.handler = callback}}

static struct k_work_q lowprio;
static struct k_work *queued_work[32];
static unsigned queued_count, sends, publishes, schedules;
static uint32_t now_ms, sent_cookie[32], sent_at[32];
static int send_error;
static struct k_work_q *zmk_workqueue_lowprio_work_q(void) { return &lowprio; }
static k_spinlock_key_t k_spin_lock(struct k_spinlock *lock) {
    assert(!lock->locked); lock->locked = 1; return 0;
}
static void k_spin_unlock(struct k_spinlock *lock, k_spinlock_key_t key) {
    assert(lock->locked); lock->locked = 0;
}
static int k_work_submit_to_queue(struct k_work_q *queue, struct k_work *work) {
    assert(queue == &lowprio);
    if (work->queued) { return 0; }
    assert(queued_count < 32);
    work->queued = true;
    queued_work[queued_count++] = work;
    return 1;
}
static int k_work_submit(struct k_work *work) {
    return k_work_submit_to_queue(&lowprio, work);
}
static int k_work_reschedule_for_queue(struct k_work_q *queue,
                                       struct k_work_delayable *work, uint32_t delay) {
    assert(queue == &lowprio);
    work->scheduled = true; work->due = now_ms + delay; schedules++; return 1;
}
static void drain_work(void) {
    unsigned steps = 0;
    while (queued_count) {
        assert(++steps < 64);
        struct k_work *work = queued_work[0];
        memmove(queued_work, queued_work + 1, (--queued_count) * sizeof(queued_work[0]));
        work->queued = false;
        work->handler(work);
    }
}
static uint32_t sys_rand32_get(void) { return 1234; }
static uint32_t sys_get_le32(const uint8_t *data) {
    return (uint32_t)data[0] | (uint32_t)data[1] << 8 |
           (uint32_t)data[2] << 16 | (uint32_t)data[3] << 24;
}
static void sys_put_le32(uint32_t value, uint8_t *data) {
    for (unsigned i = 0; i < 4; i++) { data[i] = value >> (i * 8); }
}

struct zmk_relay_event_received {
    uint8_t source;
    const char *event_name;
    const uint8_t *event_data;
    size_t event_data_size;
};
struct zmk_battery_state_changed { uint8_t state_of_charge; };
typedef struct { unsigned kind; const void *payload; } zmk_event_t;
static const struct zmk_relay_event_received *as_zmk_relay_event_received(const zmk_event_t *event) {
    return event->kind == 1 ? event->payload : NULL;
}
static const struct zmk_battery_state_changed *as_zmk_battery_state_changed(const zmk_event_t *event) {
    return event->kind == 2 ? event->payload : NULL;
}
struct zmk_split_relay_event_payload {
    struct { uint8_t sequence, event_type_size, event_data_size; } header;
    char event_type[4];
    uint8_t event_data[128];
};
static int zmk_split_central_send_relay_event(const struct zmk_split_relay_event_payload *payload) {
    assert(sends < 32);
    assert(strcmp(payload->event_type, "chq") == 0);
    assert(payload->header.event_type_size == 3 && payload->header.event_data_size == 5);
    sent_cookie[sends] = sys_get_le32(payload->event_data + 1);
    sent_at[sends++] = now_ms;
    return send_error;
}
'''


BLE_STUBS = r'''
enum peripheral_slot_state {
    PERIPHERAL_SLOT_STATE_OPEN, PERIPHERAL_SLOT_STATE_CONNECTING, PERIPHERAL_SLOT_STATE_CONNECTED
};
typedef uint8_t bt_security_t;
enum bt_security_err { BT_SECURITY_ERR_SUCCESS, BT_SECURITY_ERR_AUTH_FAIL };
#define BT_SECURITY_L2 2
#define BT_GATT_CCC_NOTIFY 1
struct bt_conn { unsigned security; };
struct bt_gatt_subscribe_params { uint16_t value_handle, value; };
struct peripheral_slot {
    enum peripheral_slot_state state;
    struct bt_conn *conn;
    struct bt_gatt_subscribe_params relay_event_subscribe_params;
    uint32_t cornix_link_cookie;
    uint32_t cornix_relay_subscribed_cookie;
    uint16_t selected_physical_layout_handle;
};
static struct peripheral_slot peripherals[2];
static struct bt_conn connections[3];
static unsigned layout_updates;
static void update_layouts(struct k_work *work) { layout_updates++; }
static K_WORK_DEFINE(update_peripherals_selected_layouts_work, update_layouts);
static int peripheral_slot_index_for_conn(struct bt_conn *conn) {
    for (int i = 0; i < 2; i++) { if (peripherals[i].conn == conn) { return i; } }
    return -EINVAL;
}
static struct peripheral_slot *peripheral_slot_for_conn(struct bt_conn *conn) {
    int index = peripheral_slot_index_for_conn(conn);
    return index < 0 ? NULL : &peripherals[index];
}
static bt_security_t bt_conn_get_security(struct bt_conn *conn) { return conn->security; }
'''


CASES = r'''
static void reset_case(void) {
    cornix_half_model_init(&model, 100);
    query_attempts = 0; query_cookie = 0;
    memset(relay_ready, 0, sizeof(relay_ready));
    memset(link_cookie, 0, sizeof(link_cookie));
    memset(recovery_cookie, 0, sizeof(recovery_cookie));
    memset(peripherals, 0, sizeof(peripherals));
    memset(connections, 0, sizeof(connections));
    publish_work.queued = false;
    query_restart_work.queued = false;
    query_recovery_work.queued = false;
    query_work.scheduled = false;
    update_peripherals_selected_layouts_work.queued = false;
    queued_count = 0; sends = 0; publishes = 0; schedules = 0; now_ms = 0; send_error = 0;
}
static void connect_half(unsigned source, unsigned connection) {
    peripherals[source] = (struct peripheral_slot){
        .state = PERIPHERAL_SLOT_STATE_CONNECTED,
        .conn = &connections[connection],
        .relay_event_subscribe_params = {.value_handle = 42, .value = BT_GATT_CCC_NOTIFY},
    };
    peripherals[source].cornix_link_cookie = cornix_half_status_link(source, true);
}
static void disconnect_half(unsigned source) {
    peripherals[source] = (struct peripheral_slot){0};
    cornix_half_status_link(source, false);
}
static void fire_query(void) {
    assert(query_work.scheduled);
    now_ms = query_work.due;
    query_work.scheduled = false;
    query_work.work.handler(&query_work.work);
    drain_work();
}
static void finish_round(void) {
    unsigned calls = 0;
    while (query_work.scheduled) { assert(++calls <= 6); fire_query(); }
}
static void identify(unsigned source, uint32_t cookie, unsigned role) {
    uint8_t data[6] = {1, role};
    sys_put_le32(cookie, data + 2);
    struct zmk_relay_event_received reply = {
        .source = source, .event_name = "chr", .event_data = data, .event_data_size = sizeof(data),
    };
    zmk_event_t event = {.kind = 1, .payload = &reply};
    role_reply_listener(&event);
}
static void report_battery(unsigned source, uint32_t cookie, unsigned level) {
    uint8_t data[6] = {1};
    sys_put_le32(cookie, data + 1);
    data[5] = (uint8_t)level;
    struct zmk_relay_event_received report = {
        .source = source, .event_name = "chb", .event_data = data, .event_data_size = sizeof(data),
    };
    zmk_event_t event = {.kind = 1, .payload = &report};
    battery_report_listener(&event);
}

static void subscribe_ready(unsigned source) {
    struct peripheral_slot *slot = &peripherals[source];
    slot->conn->security = BT_SECURITY_L2;
    cornix_relay_subscribe_complete(slot->conn, 0, &slot->relay_event_subscribe_params);
}

int main(void) {
    /* Initial backoff is unchanged, including when a send returns an error. */
    reset_case(); connect_half(0, 0); drain_work(); send_error = -ENOTCONN;
    finish_round(); assert(sends == 6);
    const uint32_t original_times[] = {1000, 3000, 7000, 15000, 31000, 63000};
    assert(memcmp(sent_at, original_times, sizeof(original_times)) == 0);

    /* Late successful CCC completion restarts one bounded round. */
    subscribe_ready(0); drain_work(); assert(query_work.scheduled);
    assert(query_work.due == 64000); finish_round(); assert(sends == 12);
    for (unsigned i = 0; i < 20; i++) { subscribe_ready(0); }
    drain_work(); assert(!query_work.scheduled && sends == 12);
    puts("PASS late-ready recovery, repeated ready, bounded send failures");

    /* Early ready must not reset/extend the initial six-attempt window. */
    reset_case(); connect_half(0, 0); drain_work();
    fire_query(); fire_query();
    uint32_t due = query_work.due; unsigned schedule_count = schedules;
    subscribe_ready(0); drain_work();
    assert(query_work.due == due && schedules == schedule_count);
    finish_round(); assert(sends == 6 && !query_work.scheduled);
    subscribe_ready(0); drain_work(); assert(!query_work.scheduled);
    puts("PASS early-ready preserves original backoff and budget");

    /* Ready captured early stays early even if its work would be delayed. */
    reset_case(); connect_half(0, 0); drain_work();
    for (unsigned i = 0; i < 5; i++) { fire_query(); }
    subscribe_ready(0); fire_query();
    assert(sends == 6 && !query_work.scheduled);
    puts("PASS early-ready at last-attempt boundary");

    /* An identity reply wins over both ready and queued recovery. */
    reset_case(); connect_half(0, 0); drain_work(); finish_round();
    identify(0, model.cookie, CORNIX_HALF_LEFT); subscribe_ready(0); drain_work();
    assert(sends == 6 && !query_work.scheduled);
    reset_case(); connect_half(0, 0); drain_work(); finish_round();
    subscribe_ready(0); identify(0, model.cookie, CORNIX_HALF_LEFT); drain_work();
    assert(sends == 6 && !query_work.scheduled);
    puts("PASS already identified and reply preceding recovery work");

    /* A queued old ready must not restart the reused slot's new session. */
    reset_case(); connect_half(0, 0); drain_work(); finish_round();
    uint32_t old_cookie = model.cookie;
    uint32_t old_link_cookie = peripherals[0].cornix_link_cookie;
    subscribe_ready(0); disconnect_half(0); connect_half(0, 2); drain_work();
    assert(model.cookie != old_cookie && !relay_ready[0]);
    cornix_half_status_relay_ready(0, old_link_cookie);
    assert(!relay_ready[0]);
    identify(0, old_cookie, CORNIX_HALF_LEFT); assert(cornix_half_model_needs_role(&model));
    finish_round(); assert(sends == 12 && !query_work.scheduled);
    cornix_relay_subscribe_complete(&connections[0], 0, &peripherals[0].relay_event_subscribe_params);
    drain_work(); assert(!query_work.scheduled);
    subscribe_ready(0); drain_work(); finish_round(); assert(sends == 18);
    puts("PASS disconnect, slot reuse, stale connection and cookie");

    /* Two late-ready peers each have at most one bounded recovery edge. */
    reset_case(); connect_half(0, 0); connect_half(1, 1); drain_work(); finish_round();
    subscribe_ready(0); drain_work(); finish_round(); assert(sends == 12);
    subscribe_ready(1); drain_work(); finish_round(); assert(sends == 18);
    subscribe_ready(0); subscribe_ready(1); drain_work(); assert(!query_work.scheduled);
    puts("PASS two halves interleaved, finite recovery per link");

    /* Ready events arriving together share a round, and new links start anew. */
    reset_case(); connect_half(0, 0); connect_half(1, 1); drain_work(); finish_round();
    subscribe_ready(0); subscribe_ready(1); drain_work(); finish_round(); assert(sends == 12);
    reset_case(); connect_half(0, 0); drain_work(); finish_round(); subscribe_ready(0);
    connect_half(1, 1); drain_work();
    finish_round(); assert(sends == 12 && !query_work.scheduled);
    puts("PASS coalesced peers and connection change ahead of queued ready");

    /* Only a success for this slot's relay params can mark its subscription. */
    reset_case(); connect_half(0, 0); connect_half(1, 1); drain_work(); finish_round();
    connections[0].security = BT_SECURITY_L2;
    cornix_relay_subscribe_complete(&connections[0], 0, &peripherals[1].relay_event_subscribe_params);
    cornix_relay_subscribe_complete(NULL, 0, &peripherals[0].relay_event_subscribe_params);
    cornix_relay_subscribe_complete(&connections[0], 5, &peripherals[0].relay_event_subscribe_params);
    split_central_security_changed(&connections[0], BT_SECURITY_L2, BT_SECURITY_ERR_SUCCESS);
    drain_work(); assert(!relay_ready[0] && !query_work.scheduled);
    peripherals[0].relay_event_subscribe_params.value = 0;
    subscribe_ready(0); drain_work(); assert(!relay_ready[0]);
    peripherals[0].relay_event_subscribe_params.value = BT_GATT_CCC_NOTIFY;
    peripherals[0].state = PERIPHERAL_SLOT_STATE_OPEN;
    subscribe_ready(0); drain_work(); assert(!relay_ready[0]);
    puts("PASS invalid params, failed/unsubscribed CCC, null and inactive connection");

    /* CCC success at L1 waits for security; no physical-layout handle required. */
    reset_case(); connect_half(0, 0); drain_work(); finish_round();
    cornix_relay_subscribe_complete(&connections[0], 0, &peripherals[0].relay_event_subscribe_params);
    assert(peripherals[0].cornix_relay_subscribed_cookie == peripherals[0].cornix_link_cookie &&
           !relay_ready[0]);
    split_central_security_changed(&connections[0], 1, BT_SECURITY_ERR_SUCCESS);
    connections[0].security = BT_SECURITY_L2;
    split_central_security_changed(&connections[0], BT_SECURITY_L2, BT_SECURITY_ERR_AUTH_FAIL);
    drain_work(); assert(!relay_ready[0] && !query_work.scheduled);
    split_central_security_changed(&connections[0], BT_SECURITY_L2, BT_SECURITY_ERR_SUCCESS);
    drain_work(); assert(relay_ready[0] && query_work.scheduled);
    finish_round(); assert(sends == 12);
    puts("PASS subscription-before-security and security errors");

    /* A handle or security alone is not enough, nor is an invalid source. */
    reset_case(); connect_half(0, 0); drain_work(); finish_round();
    connections[0].security = BT_SECURITY_L2;
    split_central_security_changed(&connections[0], BT_SECURITY_L2, BT_SECURITY_ERR_SUCCESS);
    cornix_half_status_relay_ready(255, 1);
    cornix_half_status_relay_ready(1, 1);
    cornix_half_status_relay_ready(0, 0);
    peripherals[0].relay_event_subscribe_params.value_handle = 0;
    subscribe_ready(0); drain_work(); assert(!relay_ready[0] && !query_work.scheduled);
    puts("PASS no ready from handle/security alone or unknown sources");
    /* The OLED accepts only a session-bound measured sample, never the early BAS default read. */
    reset_case(); connect_half(0, 0); drain_work();
    uint32_t battery_cookie = model.cookie;
    report_battery(0, battery_cookie, 100); drain_work();
    assert(model.sources[0].battery_known && model.sources[0].battery == 100);
    struct cornix_half_view battery_rows[CORNIX_HALF_COUNT];
    cornix_half_model_view(&model, battery_rows);
    assert(battery_rows[0].state == CORNIX_HALF_UNIDENTIFIED);
    identify(0, battery_cookie, CORNIX_HALF_LEFT); drain_work();
    cornix_half_model_view(&model, battery_rows);
    assert(battery_rows[0].state == CORNIX_HALF_READY && battery_rows[0].battery == 100);
    report_battery(0, battery_cookie, 0); drain_work();
    cornix_half_model_view(&model, battery_rows);
    assert(battery_rows[0].state == CORNIX_HALF_READY && battery_rows[0].battery == 0 &&
           battery_rows[0].low);
    report_battery(0, battery_cookie, 101); report_battery(0, battery_cookie + 1, 75);
    drain_work();
    assert(model.sources[0].battery == 0);
    uint32_t stale_battery_cookie = model.cookie;
    disconnect_half(0); connect_half(0, 2); drain_work();
    report_battery(0, stale_battery_cookie, 82); drain_work();
    assert(!model.sources[0].battery_known);
    puts("PASS measured battery relay, 100%, true zero, invalid level and stale session");

    /* Disconnecting one peer must not invalidate the still-connected peer's cookie. */
    reset_case(); connect_half(0, 0); drain_work();
    identify(0, model.cookie, CORNIX_HALF_LEFT); drain_work();
    connect_half(1, 0); drain_work();
    uint32_t shared_cookie = model.cookie;
    identify(0, shared_cookie, CORNIX_HALF_LEFT);
    identify(1, shared_cookie, CORNIX_HALF_RIGHT); drain_work();
    report_battery(0, shared_cookie, 60); drain_work();
    disconnect_half(1); drain_work();
    assert(model.cookie == shared_cookie);
    report_battery(0, shared_cookie, 59); drain_work();
    assert(model.sources[0].battery_known && model.sources[0].battery == 59);
    /* A new link advances the generation; old reports are rejected until re-query. */
    connect_half(1, 0); drain_work();
    uint32_t new_cookie = model.cookie;
    assert(new_cookie != shared_cookie);
    report_battery(0, shared_cookie, 10); drain_work();
    assert(model.sources[0].battery == 59);
    identify(0, new_cookie, CORNIX_HALF_LEFT);
    identify(1, new_cookie, CORNIX_HALF_RIGHT); drain_work();
    report_battery(0, new_cookie, 58); drain_work();
    assert(model.sources[0].battery == 58);
    puts("PASS surviving peer cookie remains valid across other-side disconnect");

    puts("SUMMARY identity recovery and battery lifecycle passed");
    return 0;
}
'''


class HalfStatusRecoveryTests(unittest.TestCase):
    source = ""

    def test_pinned_source_patch_order_and_idempotence(self):
        raw = self.source.encode()
        self.assertEqual(sha256(raw).hexdigest(), CENTRAL_SHA256)
        self.assertEqual(sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest(), CENTRAL_GIT_BLOB)
        with tempfile.TemporaryDirectory(prefix="cornix-central-patch-") as directory:
            central = Path(directory) / "central.c"
            central.write_text(self.source)
            subprocess.run([sys.executable, str(ROOT / "zephyr/patch_split_central.py"), str(central)], check=True)
            patched = patch.patch_central(central.read_text())
            central.write_text(patched)
            subprocess.run([sys.executable, str(ROOT / "zephyr/patch_split_central.py"), str(central)], check=True)
            self.assertEqual(central.read_text(), patched)
            self.assertEqual(patch.patch_central(patched), patched)
            self.assertEqual(patched.count(".subscribe = cornix_relay_subscribe_complete;"), 1)
            self.assertEqual(patched.count("slot->cornix_relay_subscribed_cookie = 0;"), 2)
            disconnect = patched.split("static void split_central_disconnected", 1)[1].split(
                "static void split_central_security_changed", 1)[0]
            self.assertNotIn("cornix_half_status_battery", disconnect)

    def test_changed_hook_contexts_fail_closed(self):
        for old, new in patch.CHANGES:
            with self.subTest(context=old[:80]):
                first_token = len(old) - len(old.lstrip())
                changed = old[:first_token] + "X" + old[first_token + 1:]
                with self.assertRaises(ValueError):
                    patch.patch_central(self.source.replace(old, changed, 1))
        modified = patch.patch_central(self.source).replace(
            "params != &slot->relay_event_subscribe_params", "params == &slot->relay_event_subscribe_params")
        with self.assertRaises(ValueError):
            patch.patch_central(modified)

    def test_actual_c_identity_lifecycle_and_subscription_hooks(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A C compiler is required for identity recovery checks")
        patched = patch.patch_central(self.source)
        headers = "\n".join(without_includes((ROOT / "zephyr/include/cornix" / name).read_text())
                            for name in ("half_state.h", "half_status.h"))
        events = "\nstatic int raise_cornix_half_status_changed(struct cornix_half_status_changed value) { publishes++; return 0; }\n"
        actual = "\n".join(without_includes((ROOT / "zephyr" / name).read_text())
                           for name in ("cornix_half_state.c", "cornix_half_status.c"))
        hooks = "\n".join(function(patched, name) for name in (
            "cornix_relay_report_ready", "cornix_relay_subscribe_complete", "split_central_security_changed"))
        with tempfile.TemporaryDirectory(prefix="cornix-identity-") as directory:
            test_c = Path(directory) / "identity_recovery.c"
            executable = Path(directory) / "identity_recovery"
            test_c.write_text(STUBS + headers + events + actual + BLE_STUBS + hooks + CASES)
            subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-Wno-unused-parameter", str(test_c), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--central-source", type=Path, required=True)
    args = parser.parse_args()
    HalfStatusRecoveryTests.source = args.central_source.read_text()
    unittest.main(argv=[__file__])

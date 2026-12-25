"""Compile the real peripheral identity/battery relay implementation with host stubs."""
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]

def without_includes(source):
    return re.sub(r"^#(?:include[^\n]*|pragma once)\n", "", source, flags=re.MULTILINE)

STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#define CONFIG_ZMK_SPLIT_ROLE_CENTRAL 0
#define CONFIG_ZMK_SPLIT_RELAY_EVENT 1
#define CONFIG_ZMK_SPLIT_RELAY_EVENT_TYPE_NAME_LEN 4
#define CONFIG_ZMK_SPLIT_RELAY_EVENT_DATA_LEN 128
#define CONFIG_SHIELD_EYELASH_SOFLE_PERIPHERAL_LEFT 1
#define CONFIG_SHIELD_EYELASH_SOFLE_PERIPHERAL_RIGHT 0
#define CONFIG_BOARD_CORNIX_PH_LEFT 1
#define CONFIG_BOARD_CORNIX_RIGHT 0
#define IS_ENABLED(x) (x)
#define BUILD_ASSERT(x, msg) _Static_assert(x, msg)
#define ZMK_EV_EVENT_BUBBLE 0
#define ZMK_EV_EVENT_HANDLED 1
#define ZMK_EVENT_DECLARE(name)
#define ZMK_EVENT_IMPL(name)
#define ZMK_SUBSCRIPTION(name, event)
#define ZMK_LISTENER(name, callback) static const void *listener_##name __attribute__((unused)) = (const void *)&callback
#define K_SECONDS(x) (x)
struct k_work { void (*handler)(struct k_work *); bool queued; };
struct k_work_q { int unused; };
struct k_spinlock { bool locked; };
typedef int k_spinlock_key_t;
#define K_WORK_DEFINE(name, callback) struct k_work name = {.handler = callback}
static struct k_work_q lowprio;
static struct k_work *work_queue[16];
static unsigned work_count;
static k_spinlock_key_t k_spin_lock(struct k_spinlock *lock) { assert(!lock->locked); lock->locked = true; return 0; }
static void k_spin_unlock(struct k_spinlock *lock, k_spinlock_key_t key) { (void)key; assert(lock->locked); lock->locked = false; }
static struct k_work_q *zmk_workqueue_lowprio_work_q(void) { return &lowprio; }
static int k_work_submit_to_queue(struct k_work_q *queue, struct k_work *work) {
    assert(queue == &lowprio);
    if (work->queued) return 0;
    assert(work_count < 16);
    work->queued = true; work_queue[work_count++] = work; return 1;
}
static void drain_work(void) {
    unsigned count = 0;
    while (work_count) {
        assert(++count < 16);
        struct k_work *work = work_queue[0];
        memmove(work_queue, work_queue + 1, (--work_count) * sizeof(work_queue[0]));
        work->queued = false; work->handler(work);
    }
}
static uint32_t sys_get_le32(const uint8_t *p) {
    return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24;
}
static void sys_put_le32(uint32_t value, uint8_t *p) {
    for (unsigned i = 0; i < 4; i++) p[i] = (uint8_t)(value >> (8 * i));
}
struct zmk_relay_event_received {
    uint8_t source;
    const char *event_name;
    const uint8_t *event_data;
    uint16_t event_data_size;
};
typedef struct { int kind; const void *payload; } zmk_event_t;
static const struct zmk_relay_event_received *as_zmk_relay_event_received(const zmk_event_t *e) {
    return e->kind == 1 ? e->payload : NULL;
}
struct zmk_split_transport_peripheral_event {
    int type;
    union {
        struct {
            struct { uint8_t sequence, event_data_size, event_type_size; } header;
            char event_type[5];
            uint8_t event_data[128];
        } relay_event;
    } data;
};
#define ZMK_SPLIT_TRANSPORT_PERIPHERAL_EVENT_TYPE_RELAY_EVENT 5
static struct zmk_split_transport_peripheral_event sent[16];
static unsigned sent_count;
static int zmk_split_peripheral_report_event(const struct zmk_split_transport_peripheral_event *e) {
    assert(sent_count < 16); sent[sent_count++] = *e; return 0;
}
'''
CASE = r'''
static void query(uint32_t cookie) {
    uint8_t data[5] = {CORNIX_ROLE_PROTOCOL_VERSION};
    sys_put_le32(cookie, data + 1);
    struct zmk_relay_event_received q = {.event_name = CORNIX_ROLE_QUERY_NAME,
        .event_data = data, .event_data_size = sizeof(data)};
    zmk_event_t event = {.kind = 1, .payload = &q};
    assert(role_query_listener(&event) == ZMK_EV_EVENT_HANDLED);
}
int main(void) {
    cornix_half_status_local_battery_sample(82);
    assert(sent_count == 0); /* Battery can be measured before the Central's role query. */
    query(0x11223344);
    drain_work();
    assert(sent_count == 2);
    assert(strcmp(sent[0].data.relay_event.event_type, CORNIX_ROLE_REPLY_NAME) == 0);
    assert(sent[0].type == ZMK_SPLIT_TRANSPORT_PERIPHERAL_EVENT_TYPE_RELAY_EVENT);
    assert(sent[0].data.relay_event.header.event_data_size == CORNIX_ROLE_REPLY_SIZE);
    assert(sys_get_le32(&sent[0].data.relay_event.event_data[2]) == 0x11223344);
    assert(strcmp(sent[1].data.relay_event.event_type, CORNIX_BATTERY_REPORT_NAME) == 0);
    assert(sent[1].data.relay_event.header.event_data_size == CORNIX_BATTERY_REPORT_SIZE);
    assert(sys_get_le32(&sent[1].data.relay_event.event_data[1]) == 0x11223344);
    assert(sent[1].data.relay_event.event_data[5] == 82);

    query(0x55667788); drain_work();
    assert(sent_count == 4);
    assert(sys_get_le32(&sent[3].data.relay_event.event_data[1]) == 0x55667788);
    assert(sent[3].data.relay_event.event_data[5] == 82);

    cornix_half_status_local_battery_sample(0); drain_work();
    assert(sent_count == 5 && sent[4].data.relay_event.event_data[5] == 0);
    cornix_half_status_local_battery_sample(0); drain_work();
    assert(sent_count == 5); /* Unchanged periodic samples do not add radio traffic. */
    cornix_half_status_local_battery_sample(101); drain_work();
    assert(sent_count == 5);
    puts("PASS peripheral measured battery relay, pre-query cache, new session, 0%, and dedup");
    return 0;
}
'''

class PeripheralBatteryRelayTests(unittest.TestCase):
    def test_real_peripheral_code_reports_only_measured_values(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler)
        headers = "\n".join(without_includes((ROOT / "zephyr/include/cornix" / name).read_text())
                            for name in ("half_state.h", "half_status.h"))
        source = without_includes((ROOT / "zephyr/cornix_half_status.c").read_text())
        with tempfile.TemporaryDirectory(prefix="half-status-peripheral-") as directory:
            cfile = Path(directory) / "test.c"
            exe = Path(directory) / "test"
            cfile.write_text(STUBS + headers + source + CASE)
            result = subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                                     "-Wno-unused-parameter", "-I", str(ROOT / "zephyr/include"),
                                     str(cfile), "-o", str(exe)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

if __name__ == "__main__":
    unittest.main(verbosity=2)

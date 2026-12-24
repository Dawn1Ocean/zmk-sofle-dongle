"""Host checks for the checked display patch and the actual OLED idle C code.

Run with --core-source pointing to the pinned app/src/display/main.c. The upstream
file is supplied separately so the config repository does not copy ZMK sources.
"""

import argparse
from hashlib import sha1, sha256
import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("patch_display_pause", ROOT / "zephyr/patch_display_pause.py")
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)


def function(source, name):
    start = source.index("void " + name + "(")
    brace = source.index("{", start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


STUBS = r'''
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stddef.h>

#define CONFIG_ARCH_POSIX 0
#define CONFIG_ZMK_DISPLAY_BLANK_ON_IDLE 0
#define CONFIG_ZMK_DISPLAY_TICK_PERIOD_MS 10
#define IS_ENABLED(value) (value)
#define BUILD_ASSERT(value, message) _Static_assert(value, message)
#define K_MSEC(value) (value)
#define K_SECONDS(value) ((value) * 1000U)
#define K_NO_WAIT 0U
#define DT_CHOSEN(name) 0
#define DEVICE_DT_GET(node) (&fake_device)
#define ZMK_EV_EVENT_BUBBLE 0
#define ZMK_LISTENER(name, callback)
#define ZMK_SUBSCRIPTION(name, event)
#define SYS_INIT(callback, level, priority)

struct device { int unused; };
struct k_work { void (*handler)(struct k_work *); };
struct k_work_q { int unused; };
struct k_work_delayable {
    struct k_work work;
    bool scheduled;
    uint32_t delay;
    struct k_work_q *queue;
};
struct k_timer { bool running; unsigned starts, stops; };
typedef int32_t atomic_t;
typedef int32_t atomic_val_t;
typedef int zmk_event_t;
#define K_WORK_DELAYABLE_DEFINE(name, callback) \
    struct k_work_delayable name = {.work = {.handler = callback}}

static struct device fake_device;
static struct k_work_q fake_display_queue, fake_system_queue;
static struct k_timer display_timer;
static uint32_t now_ms;
static bool display_initialized, device_ready;
static int on_error, off_error;
static unsigned on_calls, off_calls, lv_calls;

static uint32_t k_uptime_get_32(void) { return now_ms; }
static atomic_val_t atomic_get(const atomic_t *value) { return *value; }
static void atomic_set(atomic_t *value, atomic_val_t next) { *value = next; }
static bool zmk_display_is_initialized(void) { return display_initialized; }
static bool device_is_ready(const struct device *device) { return device_ready; }
static struct k_work_q *zmk_display_work_q(void) { return &fake_display_queue; }
static int display_blanking_on(const struct device *device) { on_calls++; return on_error; }
static int display_blanking_off(const struct device *device) { off_calls++; return off_error; }
static void lv_task_handler(void) { lv_calls++; }
static void k_timer_stop(struct k_timer *timer) { timer->running = false; timer->stops++; }
static void k_timer_start(struct k_timer *timer, uint32_t delay, uint32_t period) {
    assert(delay == 10 && period == 10);
    timer->running = true;
    timer->starts++;
}
static int k_work_reschedule_for_queue(struct k_work_q *queue,
                                       struct k_work_delayable *work, uint32_t delay) {
    work->scheduled = true;
    work->queue = queue;
    work->delay = delay;
    return 1;
}
static int k_work_reschedule(struct k_work_delayable *work, uint32_t delay) {
    return k_work_reschedule_for_queue(&fake_system_queue, work, delay);
}
static int k_work_schedule(struct k_work_delayable *work, uint32_t delay) {
    return k_work_reschedule(work, delay);
}
'''

CASES = r'''
static void run(struct k_work_delayable *work) {
    work->scheduled = false;
    work->work.handler(&work->work);
}

static void reset(uint32_t time) {
    now_ms = time;
    display_initialized = device_ready = true;
    on_error = off_error = 0;
    on_calls = off_calls = lv_calls = 0;
    display_timer = (struct k_timer){.running = true};
    cornix_display_updates_paused = blanked = false;
    boot_work.scheduled = wake_work.scheduled = blank_work.scheduled = false;
    atomic_set(&last_activity_ms, (atomic_val_t)time);
}

static void expire(void) {
    now_ms += OLED_TIMEOUT_MS;
    run(&blank_work);
}

int main(void) {
    /* Cold boot waits for display initialization, then arms its own deadline. */
    reset(100);
    display_initialized = false;
    assert(oled_idle_init() == 0);
    assert(boot_work.scheduled && boot_work.delay == 1000);
    run(&boot_work);
    assert(boot_work.scheduled && !wake_work.scheduled);
    display_initialized = true;
    now_ms += 1000;
    run(&boot_work);
    assert(wake_work.scheduled && wake_work.queue == &fake_display_queue);
    run(&wake_work);
    assert(blank_work.delay == OLED_TIMEOUT_MS - 1000);
    assert(display_timer.starts == 0 && display_timer.running);

    /* Normal input must never continually postpone the 10 ms rendering tick. */
    reset(0);
    for (unsigned i = 0; i < 20; ++i) {
        now_ms += 5;
        oled_activity(NULL);
        run(&wake_work);
        assert(blank_work.delay == OLED_TIMEOUT_MS);
    }
    assert(off_calls == 0 && display_timer.starts == 0);

    /* Successful blanking stops ticks; an already queued tick becomes a no-op. */
    reset(0);
    expire();
    assert(on_calls == 1 && blanked && cornix_display_updates_paused);
    assert(!display_timer.running && !blank_work.scheduled);
    display_tick_cb(NULL);
    assert(lv_calls == 0);

    /* An input wakes once, restarts once, and drawing then works again. */
    now_ms += 100;
    oled_activity(NULL);
    run(&wake_work);
    assert(off_calls == 1 && !blanked && !cornix_display_updates_paused);
    assert(display_timer.running && display_timer.starts == 1);
    display_tick_cb(NULL);
    assert(lv_calls == 1);
    oled_activity(NULL);
    run(&wake_work);
    assert(display_timer.starts == 1 && off_calls == 1);

    /* A failed blank leaves rendering alive and retries the hardware operation. */
    reset(0);
    on_error = -1;
    expire();
    assert(!blanked && !cornix_display_updates_paused && display_timer.running);
    assert(blank_work.scheduled && blank_work.delay == 1000);
    display_tick_cb(NULL);
    assert(lv_calls == 1);
    on_error = 0;
    now_ms += 1000;
    run(&blank_work);
    assert(blanked && !display_timer.running && on_calls == 2);

    /* A failed wake must remain paused, then recover without another key. */
    off_error = -1;
    oled_activity(NULL);
    run(&wake_work);
    assert(blanked && cornix_display_updates_paused && !display_timer.running);
    assert(wake_work.scheduled && wake_work.delay == 1000);
    display_tick_cb(NULL);
    assert(lv_calls == 1);
    off_error = 0;
    now_ms += 1000;
    run(&wake_work);
    assert(!blanked && display_timer.running && display_timer.starts == 1);
    assert(blank_work.delay == OLED_TIMEOUT_MS - 1000);

    /* An expired timeout queued before a fresh key must not blank the screen. */
    reset(0);
    now_ms = OLED_TIMEOUT_MS;
    oled_activity(NULL);
    run(&blank_work);
    assert(on_calls == 0 && !blanked && blank_work.delay == OLED_TIMEOUT_MS);
    run(&wake_work);
    assert(on_calls == 0 && display_timer.running);

    /* A stale failed-wake retry is abandoned once its input is idle again. */
    reset(0);
    expire();
    off_error = -1;
    oled_activity(NULL);
    run(&wake_work);
    assert(off_calls == 1 && wake_work.scheduled);
    now_ms += OLED_TIMEOUT_MS;
    run(&wake_work);
    assert(off_calls == 1 && !wake_work.scheduled && blanked);
    assert(!display_timer.running);

    /* Device-not-ready does not prematurely stop the display task. */
    reset(0);
    device_ready = false;
    expire();
    assert(on_calls == 0 && !blanked && display_timer.running);
    assert(blank_work.scheduled && blank_work.delay == 1000);
    device_ready = true;
    run(&blank_work);
    assert(on_calls == 1 && blanked && !display_timer.running);

    /* The 32-bit uptime wrapping during an idle period preserves the deadline. */
    reset(UINT32_MAX - 100U);
    now_ms += 200U;
    run(&blank_work);
    assert(on_calls == 0 && blank_work.delay == OLED_TIMEOUT_MS - 200U);
    now_ms += OLED_TIMEOUT_MS - 200U;
    run(&blank_work);
    assert(on_calls == 1 && blanked && !display_timer.running);

    puts("OLED C checks passed: boot, input, ticks, retry, queued timeout, uptime wrap");
    return 0;
}
'''


class DisplayPauseTests(unittest.TestCase):
    source = ""

    def test_patch_is_exact_and_idempotent(self):
        raw = self.source.encode()
        git_blob = b"blob " + str(len(raw)).encode() + b"\0" + raw
        self.assertEqual(sha1(git_blob).hexdigest(), "a86bfad51ca3ca05afa2b30cd417e4a67075b8cd")
        result = patch.patch_display(self.source)
        self.assertEqual(sha256(result.encode()).hexdigest(), patch.PATCHED_SHA256)
        self.assertEqual(patch.patch_display(result), result)

    def test_changed_upstream_and_changed_patch_are_rejected(self):
        patched = patch.patch_display(self.source)
        for changed in (self.source + "\n/* upstream change */\n", patched + "\n", patched.replace("paused = true", "paused = false")):
            with self.assertRaises(ValueError):
                patch.patch_display(changed)

    def test_actual_c_display_state(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A C compiler is required for the display-state check")
        patched = patch.patch_display(self.source)
        core_code = "static bool cornix_display_updates_paused;\n" + "\n".join(
            function(patched, name)
            for name in ("display_tick_cb", "cornix_display_pause_updates", "cornix_display_resume_updates")
        )
        idle_code = (ROOT / "zephyr/oled_idle.c").read_text()
        self.assertEqual(idle_code.count("ZMK_SUBSCRIPTION("), 2)
        idle_code = re.sub(r"^#include[^\n]*\n", "", idle_code, flags=re.MULTILINE)
        with tempfile.TemporaryDirectory(prefix="cornix-oled-") as directory:
            test_c = Path(directory) / "display_state.c"
            executable = Path(directory) / "display_state"
            test_c.write_text(STUBS + core_code + "\n" + idle_code + CASES)
            subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-parameter", str(test_c), "-o", str(executable)], check=True)
            subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core-source", type=Path, required=True)
    args = parser.parse_args()
    DisplayPauseTests.source = args.core_source.read_text()
    unittest.main(argv=[__file__])

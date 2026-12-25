"""Exact-context native Sofle RGB SPI3 power management, using the original core blob."""
from hashlib import sha1
from pathlib import Path
import sys

UPSTREAM_BLOB = "3453fb44e0d81c485a915fb3dbce108c874ce997"
MARKER = "/* sofle-local: native RGB SPI3 PM; this bus is dedicated to the WS2812 strip. */"
CHANGES = [
  [
    "#include <zephyr/drivers/led_strip.h>",
    "#include <zephyr/drivers/led_strip.h>\n#include <zephyr/pm/device.h>\n#include <errno.h>"
  ],
  [
    "static struct rgb_underglow_state state;",
    "static struct rgb_underglow_state state;\n\n/* sofle-local: native RGB SPI3 PM; this bus is dedicated to the WS2812 strip. */\nBUILD_ASSERT(DT_SAME_NODE(DT_BUS(STRIP_CHOSEN), DT_NODELABEL(spi3)),\n             \"Sofle RGB PM must not suspend another SPI bus\");\nstatic const struct device *const rgb_spi = DEVICE_DT_GET(DT_BUS(STRIP_CHOSEN));\nK_MUTEX_DEFINE(sofle_rgb_lock);\n\nstatic int sofle_rgb_pm(enum pm_device_state target, enum pm_device_action action) {\n    enum pm_device_state current;\n    int err = pm_device_state_get(rgb_spi, &current);\n    if (err != 0) {\n        return err;\n    }\n    if (current == target) {\n        return 0;\n    }\n    err = pm_device_action_run(rgb_spi, action);\n    if (err == -EALREADY) {\n        err = pm_device_state_get(rgb_spi, &current);\n        return err != 0 ? err : current == target ? 0 : -EIO;\n    }\n    return err;\n}"
  ],
  [
    "static void zmk_rgb_underglow_tick(struct k_work *work) {\n    switch",
    "static void zmk_rgb_underglow_tick(struct k_work *work) {\n    k_mutex_lock(&sofle_rgb_lock, K_FOREVER);\n    if (!state.on) {\n        k_mutex_unlock(&sofle_rgb_lock);\n        return;\n    }\n    int pm_err = sofle_rgb_pm(PM_DEVICE_STATE_ACTIVE, PM_DEVICE_ACTION_RESUME);\n    if (pm_err != 0) {\n        LOG_ERR(\"Unable to resume Sofle RGB SPI3: %d\", pm_err);\n        k_mutex_unlock(&sofle_rgb_lock);\n        return;\n    }\n    switch"
  ],
  [
    "        LOG_ERR(\"Failed to update the RGB strip (%d)\", err);\n    }\n}\n\nK_WORK_DEFINE(underglow_tick_work",
    "        LOG_ERR(\"Failed to update the RGB strip (%d)\", err);\n    }\n    k_mutex_unlock(&sofle_rgb_lock);\n}\n\nK_WORK_DEFINE(underglow_tick_work"
  ],
  [
    "K_TIMER_DEFINE(underglow_tick, zmk_rgb_underglow_tick_handler, NULL);",
    "K_TIMER_DEFINE(underglow_tick, zmk_rgb_underglow_tick_handler, NULL);\n\nstatic void zmk_rgb_underglow_off_handler(struct k_work *work) {\n    k_mutex_lock(&sofle_rgb_lock, K_FOREVER);\n    /* A queued off request from before a wake must not suspend a live strip. */\n    if (state.on) {\n        k_mutex_unlock(&sofle_rgb_lock);\n        return;\n    }\n    enum pm_device_state current;\n    int rc = pm_device_state_get(rgb_spi, &current);\n    if (rc == 0 && current == PM_DEVICE_STATE_ACTIVE) {\n        for (int i = 0; i < STRIP_NUM_PIXELS; i++) {\n            pixels[i] = (struct led_rgb){.r = 0, .g = 0, .b = 0};\n        }\n        /* Preserve the native final black frame when the bus is still active. */\n        int write_rc = led_strip_update_rgb(led_strip, pixels, STRIP_NUM_PIXELS);\n        if (write_rc != 0) {\n            LOG_ERR(\"Unable to clear Sofle RGB: %d\", write_rc);\n        }\n    }\n    rc = sofle_rgb_pm(PM_DEVICE_STATE_SUSPENDED, PM_DEVICE_ACTION_SUSPEND);\n    if (rc != 0) {\n        LOG_ERR(\"Unable to suspend Sofle RGB SPI3: %d\", rc);\n    }\n    k_mutex_unlock(&sofle_rgb_lock);\n}\nK_WORK_DEFINE(underglow_off_work, zmk_rgb_underglow_off_handler);"
  ],
  [
    "        rc = read_cb(cb_arg, &state, sizeof(state));\n        if (rc >= 0) {\n            if (state.on) {\n                k_timer_start(&underglow_tick, K_NO_WAIT, K_MSEC(50));\n            }\n\n            return 0;\n        }\n\n        return rc;",
    "        k_mutex_lock(&sofle_rgb_lock, K_FOREVER);\n        rc = read_cb(cb_arg, &state, sizeof(state));\n        if (rc >= 0) {\n            if (state.on) {\n                k_timer_start(&underglow_tick, K_NO_WAIT, K_MSEC(50));\n            } else {\n                k_timer_stop(&underglow_tick);\n                k_work_submit_to_queue(zmk_workqueue_lowprio_work_q(), &underglow_off_work);\n            }\n        }\n        k_mutex_unlock(&sofle_rgb_lock);\n        return rc >= 0 ? 0 : rc;"
  ],
  [
    "    if (state.on) {\n        k_timer_start(&underglow_tick, K_NO_WAIT, K_MSEC(50));\n    }\n\n    return 0;\n}",
    "    if (state.on) {\n        k_timer_start(&underglow_tick, K_NO_WAIT, K_MSEC(50));\n    } else {\n        k_work_submit_to_queue(zmk_workqueue_lowprio_work_q(), &underglow_off_work);\n    }\n\n    return 0;\n}"
  ],
  [
    "int zmk_rgb_underglow_on(void) {\n    if (!led_strip)\n        return -ENODEV;\n",
    "int zmk_rgb_underglow_on(void) {\n    if (!led_strip)\n        return -ENODEV;\n    k_mutex_lock(&sofle_rgb_lock, K_FOREVER);\n"
  ],
  [
    "            LOG_ERR(\"Unable to enable EXT_POWER: %d\", rc);\n        }",
    "            LOG_ERR(\"Unable to enable EXT_POWER: %d\", rc);\n            k_mutex_unlock(&sofle_rgb_lock);\n            return rc;\n        }"
  ],
  [
    "    state.on = true;\n    state.animation_step = 0;\n    k_timer_start(&underglow_tick, K_NO_WAIT, K_MSEC(50));\n\n    return zmk_rgb_underglow_save_state();\n}",
    "    state.on = true;\n    state.animation_step = 0;\n    k_timer_start(&underglow_tick, K_NO_WAIT, K_MSEC(50));\n    k_mutex_unlock(&sofle_rgb_lock);\n\n    return zmk_rgb_underglow_save_state();\n}"
  ],
  [
    "static void zmk_rgb_underglow_off_handler(struct k_work *work) {\n    for (int i = 0; i < STRIP_NUM_PIXELS; i++) {\n        pixels[i] = (struct led_rgb){r : 0, g : 0, b : 0};\n    }\n\n    led_strip_update_rgb(led_strip, pixels, STRIP_NUM_PIXELS);\n}\n\nK_WORK_DEFINE(underglow_off_work, zmk_rgb_underglow_off_handler);\n\n",
    "/* Native off work is declared beside the timer so initialization and settings can use it. */\n\n"
  ],
  [
    "int zmk_rgb_underglow_off(void) {\n    if (!led_strip)\n        return -ENODEV;\n",
    "int zmk_rgb_underglow_off(void) {\n    if (!led_strip)\n        return -ENODEV;\n    k_mutex_lock(&sofle_rgb_lock, K_FOREVER);\n    state.on = false;\n    k_timer_stop(&underglow_tick);\n"
  ],
  [
    "    k_work_submit_to_queue(zmk_workqueue_lowprio_work_q(), &underglow_off_work);\n\n    k_timer_stop(&underglow_tick);\n    state.on = false;\n\n    return zmk_rgb_underglow_save_state();",
    "    k_work_submit_to_queue(zmk_workqueue_lowprio_work_q(), &underglow_off_work);\n    k_mutex_unlock(&sofle_rgb_lock);\n\n    return zmk_rgb_underglow_save_state();"
  ]
]

def blob(data):
    return sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()

def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("Sofle native RGB source context changed: " + old[:80])
    return source.replace(old, new, 1)

def patch_rgb(raw):
    source = raw.decode()
    if MARKER in source:
        restored = source
        for old, new in reversed(CHANGES):
            restored = replace_once(restored, new, old)
        if blob(restored.encode()) != UPSTREAM_BLOB:
            raise ValueError("Sofle patched RGB differs from the reviewed original")
        return raw
    if blob(raw) != UPSTREAM_BLOB:
        raise ValueError("Sofle native RGB upstream blob changed; review before updating")
    for old, new in CHANGES:
        source = replace_once(source, old, new)
    return source.encode()

if __name__ == "__main__":
    path = Path(sys.argv[1])
    try:
        before = path.read_bytes()
        after = patch_rgb(before)
        if before != after:
            path.write_bytes(after)
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
    print("Sofle native RGB SPI3 power patch verified")

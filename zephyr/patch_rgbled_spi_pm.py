"""Maintain Cornix's local WS2812 power and battery-display fixes.

The pinned nrfx driver applies nRF52840 erratum 195 in uninit(), reached through
Zephyr's SPI SUSPEND action. GPIO rail control alone does not run that cleanup.
Battery validity comes from an existing successful core sample, independently
of its percentage. Keep these hooks local and reject upstream source drift.
"""

from hashlib import sha256
from pathlib import Path
import importlib.util
import sys


# Exact Git blob 8cb1abe2aeba0e16d4d8f53cebc53d3309f2918e (69,326 UTF-8 bytes).
# Preserve the upstream trailing newline exactly; do not normalize this input.
UPSTREAM_SHA256 = "897c170e9526cc07a25caf2d8c9233ddbec9d666d7d991cddf0e865d9e139550"
MARKER = "/* cornix-local: WS2812 SPI3 suspend/resume */"
BATTERY_MARKER = "/* cornix-local: validated LED battery sample */"
CORE_BATTERY_MARKER = "/* cornix-local: LED-only successful battery sample hook */"
CORE_BATTERY_SHA256 = "152753e9646ba980f33f79184f4c7b08b79716ff3b2da3a61f4c9f78d23a1fc4"

SPI_DEVICE = """
/* Only the dedicated Cornix WS2812 SPI3 bus is managed here. */
BUILD_ASSERT(IS_ENABLED(CONFIG_PM_DEVICE), "Cornix RGB SPI PM requires device PM");
BUILD_ASSERT(DT_SAME_NODE(DT_BUS(DT_CHOSEN(widget_rgb)), DT_NODELABEL(spi3)),
             "Cornix RGB SPI PM expects the dedicated SPI3 bus");
BUILD_ASSERT(DT_SAME_NODE(DT_CHOSEN(widget_rgb), WS2812_NODE),
             "Cornix RGB chosen node and status alias must match");
static const struct device *const ws2812_spi_dev =
    DEVICE_DT_GET(DT_BUS(DT_CHOSEN(widget_rgb)));
"""

POWER_HELPERS = """/* All callers hold ws2812_mutex, including the complete synchronous frame. */
static int ws2812_spi_pm_locked(enum pm_device_action action) {
    if (action == PM_DEVICE_ACTION_SUSPEND) {
        strip_cache_valid = false;
    }
    if (!device_is_ready(ws2812_spi_dev)) {
        strip_cache_valid = false;
        LOG_ERR("WS2812 SPI device is not ready");
        return -ENODEV;
    }

    /* Use Zephyr's state, also after system PM; do not cache a second PM state. */
    int ret = pm_device_action_run(ws2812_spi_dev, action);
    if (ret == -EALREADY) {
        return 0;
    }
    if (ret < 0) {
        strip_cache_valid = false;
        LOG_ERR("WS2812 SPI PM action %d failed (%d)", (int)action, ret);
    }
    return ret;
}

static int ws2812_power_off_locked(void) {
    int power_ret = 0;

    if (ext_power_dev) {
        int power_state = ext_power_get(ext_power_dev);
        if (power_state >= 0) {
            ext_power_is_on = power_state != 0;
        }
        /* A failed status read must not skip an explicit power-off request. */
        if (power_state < 0 || ext_power_is_on) {
            power_ret = ext_power_disable(ext_power_dev);
            if (power_ret == 0) {
                ext_power_is_on = false;
            } else {
                /* The GPIO may have changed before a settings-save error. */
                power_state = ext_power_get(ext_power_dev);
                if (power_state >= 0) {
                    ext_power_is_on = power_state != 0;
                }
                LOG_ERR("Failed to disable WS2812 external power (%d)", power_ret);
            }
        }
    }

    strip_cache_valid = false;
    /* Complete nrfx uninit/erratum cleanup even if rail control failed. */
    int spi_ret = ws2812_spi_pm_locked(PM_DEVICE_ACTION_SUSPEND);
    return power_ret < 0 ? power_ret : spi_ret;
}

"""

OLD_POWER_OFF = """    if (ext_power_dev && ext_power_is_on && ws2812_strip_can_power_off_locked()) {
        int ret = ext_power_disable(ext_power_dev);
        if (ret == 0) {
            ext_power_is_on = false;
            strip_cache_valid = false;
            LOG_INF("WS2812 idle timeout (%d ms), ext_power OFF",
                    CONFIG_RGBLED_WIDGET_EXT_POWER_TIMEOUT_MS);
        } else {
            LOG_ERR("Failed to disable WS2812 external power (%d)", ret);
        }
    }
"""

NEW_POWER_OFF = """    if (ws2812_strip_can_power_off_locked()) {
        int ret = ws2812_power_off_locked();
        if (ret == 0) {
            LOG_INF("WS2812 idle timeout (%d ms), rail and SPI suspended",
                    CONFIG_RGBLED_WIDGET_EXT_POWER_TIMEOUT_MS);
        }
    }
"""

OLD_IDLE_OFF = """        if (ext_power_dev && ext_power_is_on) {
            k_work_cancel_delayable(&ext_power_off_work);
            ext_power_disable(ext_power_dev);
            ext_power_is_on = false;
            strip_cache_valid = false;
            LOG_INF("ext_power OFF (activity state change)");
        }
"""

NEW_IDLE_OFF = """        if (ext_power_dev) {
            k_work_cancel_delayable(&ext_power_off_work);
        }
        if (ws2812_power_off_locked() == 0) {
            LOG_INF("WS2812 rail and SPI suspended (activity state change)");
        }
"""

CHANGES = [
    (
        "#include <zephyr/init.h>\n",
        "#include <zephyr/init.h>\n" + MARKER + "\n#include <zephyr/pm/device.h>\n",
    ),
    (
        "static const struct device *ws2812_dev = DEVICE_DT_GET(WS2812_NODE);\n",
        "static const struct device *ws2812_dev = DEVICE_DT_GET(WS2812_NODE);\n" + SPI_DEVICE,
    ),
    (
        "static void ext_power_off_handler(struct k_work *work) {\n",
        POWER_HELPERS + "static void ext_power_off_handler(struct k_work *work) {\n",
    ),
    (OLD_POWER_OFF, NEW_POWER_OFF),
    (
        "static int ws2812_update_strip_locked(void) {\n    bool power_is_on = true;",
        "static int ws2812_update_strip_locked(void) {\n"
        "    /* Late queued indications may not turn the bus/LEDs back on while idle.\n"
        "     * A black frame remains allowed so the idle transition can clear them. */\n"
        "    if (current_activity_state != ZMK_ACTIVITY_ACTIVE &&\n"
        "        !ws2812_strip_is_black_locked()) {\n"
        "        strip_cache_valid = false;\n"
        "        return -EAGAIN;\n"
        "    }\n\n"
        "    bool power_is_on = true;",
    ),
    (
        "    if (!power_is_on && ws2812_strip_is_black_locked()) {\n"
        "        strip_cache_valid = false;\n"
        "        return 0;\n"
        "    }",
        "    if (!power_is_on && ws2812_strip_is_black_locked()) {\n"
        "        strip_cache_valid = false;\n"
        "        return ws2812_spi_pm_locked(PM_DEVICE_ACTION_SUSPEND);\n"
        "    }",
    ),
    (
        "    int ret = ensure_ext_power_on_locked();\n"
        "    if (ret < 0) {\n"
        "        return ret;\n"
        "    }\n\n"
        "    ret = led_strip_update_rgb(ws2812_dev, led_colors, CONFIG_RGBLED_WIDGET_LED_COUNT);",
        "    int ret = ws2812_spi_pm_locked(PM_DEVICE_ACTION_RESUME);\n"
        "    if (ret < 0) {\n"
        "        return ret;\n"
        "    }\n"
        "    ret = ensure_ext_power_on_locked();\n"
        "    if (ret < 0) {\n"
        "        (void)ws2812_spi_pm_locked(PM_DEVICE_ACTION_SUSPEND);\n"
        "        return ret;\n"
        "    }\n\n"
        "    ret = led_strip_update_rgb(ws2812_dev, led_colors, CONFIG_RGBLED_WIDGET_LED_COUNT);",
    ),
    (
        "        memcpy(transmitted_colors, led_colors, sizeof(led_colors));\n"
        "        strip_cache_valid = true;\n"
        "    } else {\n"
        "        strip_cache_valid = false;\n"
        "    }\n"
        "    return ret;",
        "        memcpy(transmitted_colors, led_colors, sizeof(led_colors));\n"
        "        strip_cache_valid = true;\n"
        "    } else {\n"
        "        strip_cache_valid = false;\n"
        "        (void)ws2812_spi_pm_locked(PM_DEVICE_ACTION_SUSPEND);\n"
        "    }\n"
        "    return ret;",
    ),
    (
        "static void schedule_led_update(void) {\n"
        "    if (!led_timeout_work_ready) {\n"
        "        return;\n"
        "    }\n",
        "static void schedule_led_update(void) {\n"
        "    if (!led_timeout_work_ready) {\n"
        "        return;\n"
        "    }\n"
        "    if (current_activity_state != ZMK_ACTIVITY_ACTIVE) {\n"
        "        k_work_cancel_delayable(&led_timeout_work);\n"
        "        return;\n"
        "    }\n",
    ),
    (
        "static void led_timeout_handler(struct k_work *work) {\n"
        "    ARG_UNUSED(work);\n\n"
        "    check_shared_led_timeouts();",
        "static void led_timeout_handler(struct k_work *work) {\n"
        "    ARG_UNUSED(work);\n\n"
        "    if (current_activity_state != ZMK_ACTIVITY_ACTIVE) {\n"
        "        return;\n"
        "    }\n"
        "    check_shared_led_timeouts();",
    ),
    (
        "static void indicate_connectivity_cb(struct k_work *work) { indicate_connectivity_internal(); }",
        "static void indicate_connectivity_cb(struct k_work *work) {\n"
        "    ARG_UNUSED(work);\n"
        "    if (current_activity_state == ZMK_ACTIVITY_ACTIVE) {\n"
        "        indicate_connectivity_internal();\n"
        "    }\n"
        "}",
    ),
    (OLD_IDLE_OFF, NEW_IDLE_OFF),
]


SPI_CHANGES = list(CHANGES)

OLD_BATTERY_CACHE = """// A zero reading means \"not available\" in the widget protocol. Preserve the last
// valid local sample so an early/stale reading does not masquerade as a missing battery.
static uint8_t last_valid_battery_level;

static uint8_t get_local_battery_level(void) {
    uint8_t battery_level = zmk_battery_state_of_charge();

    if (battery_level > 0) {
        last_valid_battery_level = battery_level;
    } else if (last_valid_battery_level > 0) {
        LOG_DBG(\"Using cached battery level %d%% for transient 0%% reading\",
                last_valid_battery_level);
        battery_level = last_valid_battery_level;
    }

    return battery_level;
}
"""

NEW_BATTERY_CACHE = """/* Validity is independent of percentage: an initial successful 0% is valid.
 * The core hook only records successful samples, with no LED work or ADC read. */
#define CORNIX_LED_BATTERY_UNKNOWN 255U
static atomic_t local_battery_sample = ATOMIC_INIT(-1);

void cornix_rgbled_battery_sample(int32_t level);
void cornix_rgbled_battery_sample(int32_t level) {
    if (level >= 0 && level <= 100) {
        atomic_set(&local_battery_sample, level);
    }
}

static uint8_t get_local_battery_level(void) {
    atomic_val_t level = atomic_get(&local_battery_sample);
    return level >= 0 && level <= 100 ? (uint8_t)level : CORNIX_LED_BATTERY_UNKNOWN;
}

/* Smoothing belongs only to this LED listener, never to shared battery events. */
static struct {
    bool valid;
    float smoothed;
    uint8_t last_notified;
} led_battery_filter;
static struct k_spinlock led_battery_filter_lock;

static uint8_t filter_led_battery_level(uint8_t level, bool charging, bool *changed) {
    *changed = false;
    if (level > 100) {
        return CORNIX_LED_BATTERY_UNKNOWN;
    }

    k_spinlock_key_t key = k_spin_lock(&led_battery_filter_lock);
    if (!led_battery_filter.valid || charging || level == 0) {
        /* Zero must not be hidden behind a previously higher EMA value. */
        led_battery_filter.smoothed = (float)level;
    } else {
        led_battery_filter.smoothed = led_battery_filter.smoothed * 0.9f + (float)level * 0.1f;
    }
    uint8_t display_level = (uint8_t)(led_battery_filter.smoothed + 0.5f);
    *changed = !led_battery_filter.valid || display_level != led_battery_filter.last_notified;
    led_battery_filter.valid = true;
    led_battery_filter.last_notified = display_level;
    k_spin_unlock(&led_battery_filter_lock, key);
    return display_level;
}
"""

NEW_BATTERY_LISTENER = """static int led_battery_listener_cb(const zmk_event_t *eh) {
    if (!initialized || current_activity_state != ZMK_ACTIVITY_ACTIVE) {
        return 0;
    }

    bool is_usb_event = as_zmk_usb_conn_state_changed(eh) != NULL;
    const struct zmk_battery_state_changed *bat_ev = as_zmk_battery_state_changed(eh);
    bool is_charging = zmk_usb_is_powered();
    uint8_t display_level = CORNIX_LED_BATTERY_UNKNOWN;
    bool display_changed = false;

    if (bat_ev != NULL) {
        if (bat_ev->state_of_charge > 100) {
            return 0;
        }
        display_level = filter_led_battery_level(bat_ev->state_of_charge, is_charging,
                                                &display_changed);
    } else if (is_usb_event) {
        /* Synchronize private smoothing when charging starts/stops. */
        (void)filter_led_battery_level(get_local_battery_level(), true, &display_changed);
    }

    if (is_usb_event || is_charging) {
        indicate_battery();
    }

    if (bat_ev != NULL && !is_charging && display_changed &&
        display_level <= CONFIG_RGBLED_WIDGET_BATTERY_LEVEL_CRITICAL) {
        LOG_BATTERY(display_level, CRITICAL);
        struct blink_item blink = {.duration_ms = CONFIG_RGBLED_WIDGET_BATTERY_BLINK_MS,
                                   .color = CONFIG_RGBLED_WIDGET_BATTERY_COLOR_CRITICAL};
        k_msgq_put(&led_msgq, &blink, K_NO_WAIT);
    }
    return 0;
}
"""

OLD_BATTERY_LISTENER = r"""static int led_battery_listener_cb(const zmk_event_t *eh) {
    if (!initialized) {
        return 0;
    }
    if (current_activity_state != ZMK_ACTIVITY_ACTIVE) {
        return 0;
    }
    bool is_usb_event = (as_zmk_usb_conn_state_changed(eh) != NULL);
    struct zmk_battery_state_changed *bat_ev = as_zmk_battery_state_changed(eh);
    bool is_charging = zmk_usb_is_powered();

#if IS_ENABLED(CONFIG_RGBLED_WIDGET_WS2812)
    if (bat_ev != NULL && bat_ev->state_of_charge > 0) {
        last_valid_battery_level = bat_ev->state_of_charge;
    }
#endif
    // ==================== 新增：EMA 低通滤波平滑监听 ====================
    #if IS_ENABLED(CONFIG_ZMK_SPLIT) && !IS_ENABLED(CONFIG_ZMK_SPLIT_ROLE_CENTRAL)
        static float smoothed_battery = -1.0f;       
        static uint8_t last_notified_level = 0;      
        
        if (bat_ev != NULL) {
            uint8_t current_level = bat_ev->state_of_charge;
            
            if (!is_charging) {
                if (smoothed_battery < 0.0f) {
                    smoothed_battery = (float)current_level;
                    last_notified_level = current_level;
                } else {
                    smoothed_battery = (smoothed_battery * 0.9f) + ((float)current_level * 0.1f);
                }
                
                uint8_t display_level = (uint8_t)(smoothed_battery + 0.5f);
                
                if (display_level == last_notified_level) {
                    return 0; 
                }
                
                last_notified_level = display_level;
                bat_ev->state_of_charge = display_level; 
            } else {
                // 【充电状态】：允许数据随充电上涨，并同步内部 EMA 记忆
                smoothed_battery = (float)current_level;
                last_notified_level = current_level;
            }
        }
    #endif
    // ===================================================================


    if (is_usb_event || is_charging) {
        indicate_battery();
    }

        // check if we are in critical battery levels at state change, blink if we are
    if (bat_ev != NULL && !is_charging) {
        uint8_t battery_level = bat_ev->state_of_charge;

        if (battery_level > 0 && battery_level <= CONFIG_RGBLED_WIDGET_BATTERY_LEVEL_CRITICAL) {
            LOG_BATTERY(battery_level, CRITICAL);

            struct blink_item blink = {.duration_ms = CONFIG_RGBLED_WIDGET_BATTERY_BLINK_MS,
                                       .color = CONFIG_RGBLED_WIDGET_BATTERY_COLOR_CRITICAL};
            LOG_DBG("send a battery blink item from msgq, color %d, duration %d, bat level %d", 
                    blink.color, blink.duration_ms, battery_level);
            k_msgq_put(&led_msgq, &blink, K_NO_WAIT);
        }
    }
    return 0;
}
"""

BATTERY_CHANGES = [
    (
        "#include <zephyr/kernel.h>\n",
        "#include <zephyr/kernel.h>\n" + BATTERY_MARKER + "\n"
        "#include <zephyr/sys/atomic.h>\n#include <zephyr/spinlock.h>\n",
    ),
    (OLD_BATTERY_CACHE, NEW_BATTERY_CACHE),
    (
        "    bool is_full = (battery_level >= 99);",
        "    bool battery_known = battery_level <= 100;\n"
        "    bool is_full = battery_known && battery_level >= 99;",
    ),
    (
        "    if (is_charging) {\n        color_idx = CONFIG_RGBLED_WIDGET_BATTERY_COLOR_CHARGING;",
        "    if (!battery_known) {\n"
        "        color_idx = CONFIG_RGBLED_WIDGET_BATTERY_COLOR_MISSING;\n"
        "        pattern.type = ANIM_BLINK;\n"
        "        pattern.period_ms = 1000;\n"
        "        pattern.start_color = color_idx;\n"
        "        pattern.end_color = 0;\n"
        "        ret = set_status_led(STATUS_BATTERY, color_idx,\n"
        "                             CONFIG_RGBLED_WIDGET_BATTERY_BLINK_MS, false);\n"
        "    } else if (is_charging) {\n        color_idx = CONFIG_RGBLED_WIDGET_BATTERY_COLOR_CHARGING;",
    ),
    (
        "        if (battery_level == 0) {\n"
        "            color_idx = CONFIG_RGBLED_WIDGET_BATTERY_COLOR_MISSING;\n"
        "            pattern.type = ANIM_BLINK;\n"
        "            pattern.period_ms = 1000;\n"
        "            pattern.start_color = color_idx;\n"
        "            pattern.end_color = 0; // Black\n"
        "        } else if (battery_level <= CONFIG_RGBLED_WIDGET_BATTERY_LEVEL_CRITICAL) {",
        "        if (battery_level <= CONFIG_RGBLED_WIDGET_BATTERY_LEVEL_CRITICAL) {",
    ),
    (
        "    if (battery_level == 0) {\n"
        "        LOG_INF(\"Battery level undetermined (zero), blinking %s\",",
        "    if (battery_level > 100) {\n"
        "        LOG_INF(\"Battery level undetermined, blinking %s\",",
    ),
    ("    while (battery_level == 0 && retry++ < 10) {",
     "    while (battery_level > 100 && retry++ < 10) {"),
    ("            while (peripheral_level == 0 && retry++ < (CONFIG_RGBLED_WIDGET_BATTERY_BLINK_MS +",
     "            while (peripheral_level > 100 && retry++ < (CONFIG_RGBLED_WIDGET_BATTERY_BLINK_MS +"),
]

CORE_HOOK_GUARD = """#if IS_ENABLED(CONFIG_RGBLED_WIDGET_WS2812) && IS_ENABLED(CONFIG_ZMK_SPLIT) && \\
    !IS_ENABLED(CONFIG_ZMK_SPLIT_ROLE_CENTRAL) && \\
    (IS_ENABLED(CONFIG_BOARD_CORNIX_PH_LEFT) || IS_ENABLED(CONFIG_BOARD_CORNIX_RIGHT))
"""

CORE_CHANGES = [
    (
        "#include <zmk/workqueue.h>\n",
        "#include <zmk/workqueue.h>\n" + CORE_BATTERY_MARKER + "\n" + CORE_HOOK_GUARD
        + "void cornix_rgbled_battery_sample(int32_t level);\n#endif\n",
    ),
    (
        "    if (last_state_of_charge != state_of_charge.val1) {",
        CORE_HOOK_GUARD
        + "    /* Observe the existing successful sample; preserve core/BAS/event behavior. */\n"
        + "    if (state_of_charge.val1 >= 0 && state_of_charge.val1 <= 100) {\n"
        + "        cornix_rgbled_battery_sample(state_of_charge.val1);\n"
        + "    }\n#endif\n\n"
        + "    if (last_state_of_charge != state_of_charge.val1) {",
    ),
]


def _replace_checked(source, changes, label):
    for old, new in changes:
        if source.count(old) != 1:
            raise ValueError(label + " context changed; review pinned source")
        source = source.replace(old, new, 1)
    return source


def _original_widget(source):
    if MARKER in source:
        original = source
        if BATTERY_MARKER in source:
            # Reverse every edit, including the listener, before the strict hash check.
            original = _replace_checked(original, [(NEW_BATTERY_LISTENER, OLD_BATTERY_LISTENER)],
                                        "Cornix LED battery listener")
            original = _replace_checked(original, [(new, old) for old, new in reversed(BATTERY_CHANGES)],
                                        "Cornix LED battery")
        for old, new in reversed(SPI_CHANGES):
            if original.count(new) != 1:
                raise ValueError("Cornix RGB SPI PM patch is incomplete or changed; restore clean widget.c")
            original = original.replace(new, old, 1)
        if sha256(original.encode()).hexdigest() != UPSTREAM_SHA256:
            raise ValueError("Cornix RGB widget changed outside SPI PM patch; review the pinned module")
        return original

    if sha256(source.encode()).hexdigest() != UPSTREAM_SHA256:
        raise ValueError("Cornix RGB widget differs from pinned source; review before applying SPI PM patch")
    return source


def patch_widget(source):
    source = _original_widget(source)
    source = _replace_checked(source, SPI_CHANGES, "Cornix RGB SPI PM")
    source = _replace_checked(source, BATTERY_CHANGES, "Cornix LED battery")
    return _replace_checked(source, [(OLD_BATTERY_LISTENER, NEW_BATTERY_LISTENER)],
                            "Cornix LED battery listener")


def _unpatch_battery_initial_sample(source):
    patch_path = Path(__file__).with_name("patch_battery_initial_sample.py")
    spec = importlib.util.spec_from_file_location("cornix_battery_initial_sample_patch", patch_path)
    if spec is None or spec.loader is None:
        raise ValueError("Unable to load the battery initial-sample patch for reverse validation")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.unpatch_battery(source)


def patch_core_battery(source):
    if CORE_BATTERY_MARKER in source:
        source_without_initial_sample = _unpatch_battery_initial_sample(source)
        original = _replace_checked(
            source_without_initial_sample,
            [(new, old) for old, new in reversed(CORE_CHANGES)],
            "Cornix LED battery core hook",
        )
        if sha256(original.encode()).hexdigest() != CORE_BATTERY_SHA256:
            raise ValueError("Cornix battery core changed outside LED hook; review pinned source")
        return source
    if sha256(source.encode()).hexdigest() != CORE_BATTERY_SHA256:
        raise ValueError("Cornix battery core differs from pinned source; review before applying LED hook")
    return _replace_checked(source, CORE_CHANGES, "Cornix LED battery core hook")


def main():
    if len(sys.argv) != 3:
        sys.exit("Usage: patch_rgbled_spi_pm.py PATH_TO_RGBLED_WIDGET_C PATH_TO_CORE_BATTERY_C")
    target = Path(sys.argv[1])
    core = Path(sys.argv[2])
    try:
        original = target.read_text()
        original_core = core.read_text()
        # Validate both complete source files before changing either dependency.
        patched = patch_widget(original)
        patched_core = patch_core_battery(original_core)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    if patched != original:
        target.write_text(patched)
    if patched_core != original_core:
        core.write_text(patched_core)
    print("Cornix RGB SPI power-management hooks verified")
    print("Cornix LED battery validity and event isolation hooks verified")


if __name__ == "__main__":
    main()

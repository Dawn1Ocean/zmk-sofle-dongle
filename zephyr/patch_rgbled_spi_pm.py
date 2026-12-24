"""Suspend Cornix's dedicated WS2812 SPI3 bus when its indicators turn off.

The pinned nrfx driver applies nRF52840 erratum 195 in uninit(), reached through
Zephyr's SPI SUSPEND action. GPIO rail control alone does not run that cleanup.
Keep this patch local to the Cornix config and reject upstream source drift.
"""

from hashlib import sha256
from pathlib import Path
import sys


# Exact Git blob 8cb1abe2aeba0e16d4d8f53cebc53d3309f2918e (69,326 UTF-8 bytes).
# Preserve the upstream trailing newline exactly; do not normalize this input.
UPSTREAM_SHA256 = "897c170e9526cc07a25caf2d8c9233ddbec9d666d7d991cddf0e865d9e139550"
MARKER = "/* cornix-local: WS2812 SPI3 suspend/resume */"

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


def patch_widget(source):
    if MARKER in source:
        original = source
        for old, new in reversed(CHANGES):
            if original.count(new) != 1:
                raise ValueError("Cornix RGB SPI PM patch is incomplete or changed; restore clean widget.c")
            original = original.replace(new, old, 1)
        if sha256(original.encode()).hexdigest() != UPSTREAM_SHA256:
            raise ValueError("Cornix RGB widget changed outside SPI PM patch; review the pinned module")
        return source

    if sha256(source.encode()).hexdigest() != UPSTREAM_SHA256:
        raise ValueError("Cornix RGB widget differs from pinned source; review before applying SPI PM patch")
    for old, new in CHANGES:
        if source.count(old) != 1:
            raise ValueError("Cornix RGB SPI PM context changed; review the pinned module")
        source = source.replace(old, new, 1)
    return source


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: patch_rgbled_spi_pm.py PATH_TO_RGBLED_WIDGET_C")
    target = Path(sys.argv[1])
    try:
        original = target.read_text()
        patched = patch_widget(original)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    if patched != original:
        target.write_text(patched)
    print("Cornix RGB SPI power-management hooks verified")


if __name__ == "__main__":
    main()

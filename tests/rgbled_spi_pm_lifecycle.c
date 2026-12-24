/* Host harness for actual helper/function bodies extracted from patched widget.c.
 * Faults represent device PM, rail control and synchronous SPI errors. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>
#include <limits.h>

#define CONFIG_RGBLED_WIDGET_WS2812 1
#define CONFIG_RGBLED_WIDGET_ANIMATIONS 1
#define CONFIG_RGBLED_WIDGET_LED_COUNT 2
#define CONFIG_RGBLED_WIDGET_EXT_POWER_SETTLE_MS 10
#define CONFIG_RGBLED_WIDGET_EXT_POWER_TIMEOUT_MS 1000
#define CONFIG_RGBLED_WIDGET_ANIMATION_TICK_MS 125
#define CONFIG_ZMK_BATTERY_REPORTING 0
#define SHOW_LAYER_COLORS 0
#define IS_ENABLED(x) (x)
#define ARG_UNUSED(x) ((void)(x))
#define LOG_INF(...) ((void)0)
#define LOG_ERR(...) ((void)0)
#define K_FOREVER -1
#define K_NO_WAIT 0
#define K_MSEC(x) (x)
#define ANIM_STATIC 0
#define STATUS_CUSTOM 0
#define PRIORITY_AMBIENT 5

enum pm_device_action { PM_DEVICE_ACTION_SUSPEND, PM_DEVICE_ACTION_RESUME };
enum zmk_activity_state { ZMK_ACTIVITY_ACTIVE, ZMK_ACTIVITY_IDLE, ZMK_ACTIVITY_SLEEP };
struct device { int id; };
struct led_rgb { uint8_t r, g, b; };
struct led_state {
    int current_color, base_color, status_type, priority;
    bool is_shared, is_persistent;
    uint32_t share_end_time, share_timeout_ms;
    struct { int type; } anim;
};
struct k_work { int unused; };
struct k_work_delayable { int unused; };
struct zmk_activity_state_changed { enum zmk_activity_state state; };
typedef struct zmk_activity_state_changed zmk_event_t;

static struct device spi_device = {1}, strip_device = {2}, power_device = {3};
static const struct device *const ws2812_spi_dev = &spi_device;
static const struct device *ws2812_dev = &strip_device;
static const struct device *ext_power_dev;
static struct led_rgb led_colors[2], transmitted_colors[2];
static struct led_state led_states[2];
static bool strip_cache_valid, ext_power_is_on, led_timeout_work_ready;
static enum zmk_activity_state current_activity_state;
static struct k_work_delayable ext_power_off_work, led_timeout_work;
static int ws2812_mutex, lock_depth, rail, bus_active;
static bool device_ready;
static int fail_resume, fail_suspend, fail_enable, fail_disable, fail_read, fail_frame;
static int frame_count, scheduled, cancelled, connectivity_count, animation_count;
static char trace[128];
static size_t trace_len;

static void mark(char ch) { assert(trace_len + 1 < sizeof(trace)); trace[trace_len++] = ch; trace[trace_len] = 0; }
static void clear_trace(void) { trace_len = 0; trace[0] = 0; }
static void k_mutex_lock(int *mutex, int timeout) { (void)mutex; (void)timeout; assert(lock_depth == 0); lock_depth++; }
static void k_mutex_unlock(int *mutex) { (void)mutex; assert(lock_depth == 1); lock_depth--; }
static bool device_is_ready(const struct device *dev) { (void)dev; return device_ready; }
static int pm_device_action_run(const struct device *dev, enum pm_device_action action) {
    assert(dev == ws2812_spi_dev && lock_depth == 1);
    bool resume = action == PM_DEVICE_ACTION_RESUME;
    mark(resume ? 'R' : 'S');
    if (bus_active == resume) return -EALREADY;
    int error = resume ? fail_resume : fail_suspend;
    if (error) return error;
    bus_active = resume;
    return 0;
}
static int ext_power_get(const struct device *dev) { assert(dev == ext_power_dev); return fail_read ? fail_read : rail; }
static int ext_power_enable(const struct device *dev) {
    assert(dev == ext_power_dev && lock_depth == 1);
    mark('E');
    if (fail_enable) return fail_enable;
    rail = 1;
    return 0;
}
static int ext_power_disable(const struct device *dev) {
    assert(dev == ext_power_dev && lock_depth == 1);
    mark('D');
    if (fail_disable) return fail_disable;
    rail = 0;
    return 0;
}
static int led_strip_update_rgb(const struct device *dev, struct led_rgb *pixels, int count) {
    assert(dev == ws2812_dev && pixels == led_colors && count == 2);
    assert(lock_depth == 1 && rail == 1 && bus_active == 1);
    mark('T'); frame_count++;
    return fail_frame;
}
static int k_work_cancel_delayable(struct k_work_delayable *work) { (void)work; cancelled++; return 0; }
static int k_work_reschedule(struct k_work_delayable *work, int delay) { (void)work; (void)delay; scheduled++; return 1; }
static void k_msleep(int delay) { assert(delay == CONFIG_RGBLED_WIDGET_EXT_POWER_SETTLE_MS); }
static uint32_t k_uptime_get_32(void) { return 100; }
static void check_shared_led_timeouts(void) { animation_count++; }
static void update_all_animations(void) { animation_count++; }
static void indicate_connectivity_internal(void) { connectivity_count++; }
static void indicate_connectivity(void) { connectivity_count++; }
static struct zmk_activity_state_changed *as_zmk_activity_state_changed(const zmk_event_t *ev) {
    return (struct zmk_activity_state_changed *)ev;
}

#include "extracted_widget.c"

static void reset(void) {
    memset(led_colors, 0, sizeof(led_colors));
    memset(transmitted_colors, 0, sizeof(transmitted_colors));
    memset(led_states, 0, sizeof(led_states));
    ext_power_dev = &power_device;
    current_activity_state = ZMK_ACTIVITY_ACTIVE;
    rail = bus_active = 1;
    device_ready = ext_power_is_on = led_timeout_work_ready = true;
    strip_cache_valid = false;
    lock_depth = frame_count = scheduled = cancelled = connectivity_count = animation_count = 0;
    fail_resume = fail_suspend = fail_enable = fail_disable = fail_read = fail_frame = 0;
    clear_trace();
}
static void asleep(void) { rail = bus_active = 0; ext_power_is_on = false; }
static void color(void) { led_colors[0].r = 64; }
static int update(void) {
    k_mutex_lock(&ws2812_mutex, K_FOREVER);
    int ret = ws2812_update_strip_locked();
    k_mutex_unlock(&ws2812_mutex);
    return ret;
}

int main(void) {
    /* 1. Initial clear frame is valid on an already-active SPI bus; idle uninitializes. */
    reset(); ws2812_strip_init();
    assert(strcmp(trace, "RT") == 0 && frame_count == 1 && strip_cache_valid);
    clear_trace(); ext_power_off_handler(NULL);
    assert(strcmp(trace, "DS") == 0 && rail == 0 && bus_active == 0 && !strip_cache_valid);

    /* 2. Resume precedes both rail enable and first frame. Identical static frame is cached. */
    reset(); asleep(); color();
    assert(update() == 0 && strcmp(trace, "RET") == 0);
    assert(rail && bus_active && strip_cache_valid);
    clear_trace(); assert(update() == 0 && trace_len == 0 && frame_count == 1);

    /* 3. A failed resume sends nothing and cannot power the LEDs. */
    reset(); asleep(); color(); fail_resume = -EIO;
    assert(update() == -EIO && strcmp(trace, "R") == 0);
    assert(!rail && !bus_active && !strip_cache_valid && frame_count == 0);

    /* 4. Rail enable failure suspends the newly resumed bus, retaining the original error. */
    reset(); asleep(); color(); fail_enable = -EIO;
    assert(update() == -EIO && strcmp(trace, "RES") == 0);
    assert(!bus_active && frame_count == 0);

    /* 5. SPI frame error also uninitializes; the unsent frame never becomes cached. */
    reset(); asleep(); color(); fail_frame = -EIO;
    assert(update() == -EIO && strcmp(trace, "RETS") == 0);
    assert(!bus_active && !strip_cache_valid && frame_count == 1);

    /* 6. Failed suspend is retried even when the rail is already off. */
    reset(); fail_suspend = -EBUSY; ext_power_off_handler(NULL);
    assert(strcmp(trace, "DS") == 0 && !rail && bus_active && !strip_cache_valid);
    clear_trace(); fail_suspend = 0; ext_power_off_handler(NULL);
    assert(strcmp(trace, "S") == 0 && !bus_active);

    /* 7. Failed rail disable must not invent an OFF state; SPI still gets cleaned up. */
    reset(); fail_disable = -EIO; ext_power_off_handler(NULL);
    assert(strcmp(trace, "DS") == 0 && rail && ext_power_is_on && !bus_active);
    clear_trace(); fail_disable = 0; ext_power_off_handler(NULL);
    assert(strcmp(trace, "DS") == 0 && !rail && !ext_power_is_on);

    /* 8. Unknown rail status is explicitly driven off; it is not guessed to be off. */
    reset(); fail_read = -EIO; ext_power_off_handler(NULL);
    assert(strcmp(trace, "DS") == 0 && !rail && !ext_power_is_on && !bus_active);

    /* 9. IDLE clears a lit frame before rail-off/suspend, including initially-suspended SPI. */
    reset(); color(); bus_active = 0;
    struct zmk_activity_state_changed idle = {.state = ZMK_ACTIVITY_IDLE};
    assert(led_activity_listener_cb(&idle) == 0);
    assert(strcmp(trace, "RTDS") == 0 && !rail && !bus_active);
    assert(current_activity_state == ZMK_ACTIVITY_IDLE && !strip_cache_valid);

    /* 10. Old queued indications cannot resume SPI/enable the rail while idle. */
    clear_trace(); color(); assert(update() == -EAGAIN && trace_len == 0);
    int old_scheduled = scheduled, old_connections = connectivity_count;
    schedule_led_update(); indicate_connectivity_cb(NULL); led_timeout_handler(NULL);
    assert(scheduled == old_scheduled && connectivity_count == old_connections && animation_count == 0);

    /* 11. ACTIVE restores indications and allows the next frame to resume normally. */
    struct zmk_activity_state_changed active = {.state = ZMK_ACTIVITY_ACTIVE};
    assert(led_activity_listener_cb(&active) == 0 && connectivity_count == old_connections + 1);
    clear_trace(); assert(update() == 0 && strcmp(trace, "RET") == 0);

    /* 12. SLEEP when already off does not send a black frame or re-enable hardware. */
    reset(); asleep();
    struct zmk_activity_state_changed sleep = {.state = ZMK_ACTIVITY_SLEEP};
    assert(led_activity_listener_cb(&sleep) == 0);
    assert(strcmp(trace, "SS") == 0 && !rail && !bus_active && frame_count == 0);

    /* 13. Missing/unready device fails safely before any rail or SPI operation. */
    reset(); asleep(); color(); device_ready = false;
    assert(update() == -ENODEV && trace_len == 0 && !rail && frame_count == 0);

    /* 14. Current rail state overrides a stale local ON cache; black never powers it up. */
    reset(); rail = 0; ext_power_is_on = true;
    assert(update() == 0 && strcmp(trace, "S") == 0 && frame_count == 0 && !bus_active);
    puts("RGB SPI PM: 14 lifecycle and fault cases passed");
    return 0;
}

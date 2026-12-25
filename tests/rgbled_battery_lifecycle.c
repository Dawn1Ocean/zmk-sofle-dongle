/* Real LED/core battery function bodies are included below; only devices/events are mocked. */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <errno.h>

#define CONFIG_RGBLED_WIDGET_WS2812 1
#define CONFIG_ZMK_SPLIT 1
#ifdef TEST_CENTRAL
#define CONFIG_ZMK_SPLIT_ROLE_CENTRAL 1
#else
#define CONFIG_ZMK_SPLIT_ROLE_CENTRAL 0
#endif
#define CONFIG_BOARD_CORNIX_PH_LEFT 1
#define CONFIG_BOARD_CORNIX_RIGHT 0
#define CONFIG_ZMK_BATTERY_REPORTING_FETCH_MODE_STATE_OF_CHARGE 1
#define CONFIG_ZMK_BATTERY_REPORTING_FETCH_MODE_LITHIUM_VOLTAGE 0
#define CONFIG_BT_BAS 1
#define CONFIG_RGBLED_WIDGET_LED_COUNT 2
#define CONFIG_RGBLED_WIDGET_BATTERY_LEVEL_CRITICAL 5
#define CONFIG_RGBLED_WIDGET_BATTERY_LEVEL_LOW 20
#define CONFIG_RGBLED_WIDGET_BATTERY_LEVEL_HIGH 80
#define CONFIG_RGBLED_WIDGET_BATTERY_COLOR_CRITICAL 1
#define CONFIG_RGBLED_WIDGET_BATTERY_COLOR_LOW 1
#define CONFIG_RGBLED_WIDGET_BATTERY_COLOR_MEDIUM 3
#define CONFIG_RGBLED_WIDGET_BATTERY_COLOR_HIGH 2
#define CONFIG_RGBLED_WIDGET_BATTERY_COLOR_CHARGING 2
#define CONFIG_RGBLED_WIDGET_BATTERY_COLOR_MISSING 5
#define CONFIG_RGBLED_WIDGET_BATTERY_BLINK_MS 2000
#define IS_ENABLED(x) (x)
#define LOG_INF(...) ((void)0)
#define LOG_DBG(...) ((void)0)
#define LOG_ERR(...) ((void)0)
#define LOG_WRN(...) ((void)0)
#define LOG_BATTERY(...) ((void)0)
#define K_NO_WAIT 0
#define STATUS_BATTERY 0
#define ANIM_STATIC 0
#define ANIM_PULSE 1
#define ANIM_BLINK 2
#define SENSOR_CHAN_GAUGE_STATE_OF_CHARGE 1

typedef int32_t atomic_t;
typedef int32_t atomic_val_t;
#define ATOMIC_INIT(x) (x)
static atomic_val_t atomic_get(const atomic_t *p) { return *p; }
static atomic_val_t atomic_set(atomic_t *p, atomic_val_t v) { int old = *p; *p = v; return old; }
struct k_spinlock { int locked; };
typedef int k_spinlock_key_t;
static k_spinlock_key_t k_spin_lock(struct k_spinlock *lock) { assert(!lock->locked); lock->locked = 1; return 0; }
static void k_spin_unlock(struct k_spinlock *lock, k_spinlock_key_t key) { (void)key; assert(lock->locked); lock->locked = 0; }
struct animation_state { int type, period_ms; uint8_t start_color, end_color; };
struct led_state { uint8_t current_color; };
static struct led_state led_states[2];
static uint8_t led_layer_color;
struct blink_item { uint8_t color; uint16_t duration_ms, sleep_ms; };
struct zmk_battery_state_changed { uint8_t state_of_charge; };
typedef struct { int kind; struct zmk_battery_state_changed battery; } zmk_event_t;
enum zmk_activity_state { ZMK_ACTIVITY_ACTIVE, ZMK_ACTIVITY_IDLE, ZMK_ACTIVITY_SLEEP };
static enum zmk_activity_state current_activity_state;
static bool initialized, usb_powered;
static int led_msgq, queued, indications, fetches, channel_reads, raised, bas_writes;
static int fetch_error, read_error;
static int32_t sampled;
static uint8_t last_state_of_charge, bas_level, last_event, last_color, queued_color;
static bool battery_state_initialized;
static uint16_t last_duration;
static bool last_persistent;
static struct animation_state last_pattern;
static const struct zmk_battery_state_changed *as_zmk_battery_state_changed(const zmk_event_t *event) {
    return event->kind == 1 ? &event->battery : NULL;
}
static const void *as_zmk_usb_conn_state_changed(const zmk_event_t *event) { return event->kind == 2 ? event : NULL; }
static bool zmk_usb_is_powered(void) { return usb_powered; }
static uint8_t get_primary_led_for_status(int status) { assert(status == STATUS_BATTERY); return 0; }
static int set_status_led(int status, uint8_t color, uint16_t duration, bool persistent) {
    assert(status == STATUS_BATTERY);
    indications++; last_color = color; last_duration = duration; last_persistent = persistent;
    return 0;
}
static int set_led_pattern(uint8_t led, struct animation_state *pattern) { assert(led == 0); last_pattern = *pattern; return 0; }
static int k_msgq_put(int *queue, const struct blink_item *blink, int timeout) {
    assert(queue == &led_msgq && timeout == K_NO_WAIT);
    queued++; queued_color = blink->color;
    return 0;
}
struct device { int dummy; };
struct sensor_value { int32_t val1, val2; };
static struct device battery_device;
static int sensor_sample_fetch_chan(const struct device *dev, int channel) {
    assert(dev == &battery_device && channel == SENSOR_CHAN_GAUGE_STATE_OF_CHARGE);
    fetches++; return fetch_error;
}
static int sensor_channel_get(const struct device *dev, int channel, struct sensor_value *value) {
    assert(dev == &battery_device && channel == SENSOR_CHAN_GAUGE_STATE_OF_CHARGE);
    channel_reads++; value->val1 = sampled; value->val2 = 0; return read_error;
}
static uint8_t bt_bas_get_battery_level(void) { return bas_level; }
static int bt_bas_set_battery_level(uint8_t level) {
    bas_writes++;
    if (level > 100) return -EINVAL;
    bas_level = level; return 0;
}
static int raise_zmk_battery_state_changed(struct zmk_battery_state_changed event);

#include "extracted_battery.c"

static int raise_zmk_battery_state_changed(struct zmk_battery_state_changed event) {
    const zmk_event_t shared = {.kind = 1, .battery = event};
    raised++; last_event = event.state_of_charge;
    int rc = led_battery_listener_cb(&shared);
    assert(shared.battery.state_of_charge == event.state_of_charge);
    return rc;
}

static void reset(void) {
    atomic_set(&local_battery_sample, -1);
    memset(&led_battery_filter, 0, sizeof(led_battery_filter));
    memset(led_states, 0, sizeof(led_states));
    memset(&last_pattern, 0, sizeof(last_pattern));
    led_battery_filter_lock.locked = 0;
    current_activity_state = ZMK_ACTIVITY_ACTIVE;
    initialized = true; usb_powered = false;
    queued = indications = fetches = channel_reads = raised = bas_writes = 0;
    fetch_error = read_error = sampled = 0;
    last_state_of_charge = 0; battery_state_initialized = false; bas_level = 100;
    last_event = last_color = queued_color = 255;
}

int main(void) {
    reset();
#ifdef TEST_CENTRAL
    sampled = 50; assert(zmk_battery_update(&battery_device) == 0);
    assert(get_local_battery_level() == CORNIX_LED_BATTERY_UNKNOWN && bas_level == 50);
    puts("RGB battery: central hook excluded");
    return 0;
#else
    /* 1. No successful sample is unknown; indication/getter never request an ADC sample. */
    initialized = false;
    assert(get_local_battery_level() == CORNIX_LED_BATTERY_UNKNOWN);
    indicate_battery();
    assert(last_color == CONFIG_RGBLED_WIDGET_BATTERY_COLOR_MISSING && last_pattern.type == ANIM_BLINK);
    assert(fetches == 0 && channel_reads == 0);

    /* 2. The first successful 0 is a real measurement and raises the core event. */
    sampled = 0; assert(zmk_battery_update(&battery_device) == 0);
    assert(raised == 1 && last_event == 0 && fetches == 1 && channel_reads == 1 && bas_level == 0);
    assert(get_local_battery_level() == 0);
    indicate_battery();
    assert(last_color == CONFIG_RGBLED_WIDGET_BATTERY_COLOR_CRITICAL && last_pattern.type == ANIM_PULSE);
    assert(fetches == 1 && channel_reads == 1);

    /* 3. Failed fetch/channel-get cannot mark an unmeasured sample as valid. */
    reset(); fetch_error = -EIO;
    assert(zmk_battery_update(&battery_device) == -EIO && channel_reads == 0);
    assert(get_local_battery_level() == CORNIX_LED_BATTERY_UNKNOWN);
    fetch_error = 0; read_error = -EIO;
    assert(zmk_battery_update(&battery_device) == -EIO);
    assert(get_local_battery_level() == CORNIX_LED_BATTERY_UNKNOWN && raised == 0 && bas_writes == 0);

    /* 4. Successful samples preserve raw events and BAS values; EMA is LED-private. */
    reset(); sampled = 90; assert(zmk_battery_update(&battery_device) == 0);
    sampled = 80; assert(zmk_battery_update(&battery_device) == 0);
    assert(last_state_of_charge == 80 && last_event == 80 && bas_level == 80);
    assert(get_local_battery_level() == 80 && led_battery_filter.last_notified == 89);

    /* 5. True zero bypasses an old high EMA and triggers the existing critical red. */
    sampled = 0; assert(zmk_battery_update(&battery_device) == 0);
    assert(get_local_battery_level() == 0 && last_event == 0 && bas_level == 0);
    assert(led_battery_filter.last_notified == 0 && queued == 1 && queued_color == 1);

    /* 6. Stable zero is neither unknown nor an endless retry/notification source. */
    int old_raised = raised, old_queued = queued, old_fetches = fetches;
    assert(zmk_battery_update(&battery_device) == 0);
    assert(get_local_battery_level() == 0 && raised == old_raised && queued == old_queued);
    assert(fetches == old_fetches + 1);

    /* 7. All out-of-range hook input is rejected without destroying a valid last sample. */
    cornix_rgbled_battery_sample(42);
    cornix_rgbled_battery_sample(-1); cornix_rgbled_battery_sample(101);
    cornix_rgbled_battery_sample(255); cornix_rgbled_battery_sample(300);
    assert(get_local_battery_level() == 42);
    sampled = 101; assert(zmk_battery_update(&battery_device) == -EINVAL);
    assert(get_local_battery_level() == 42); /* Core's existing invalid-BAS error remains unchanged. */

    /* 8. Unknown while charging is distinct from measured 0, and from a full battery. */
    reset(); usb_powered = true; indicate_battery();
    assert(last_color == 5 && last_pattern.type == ANIM_BLINK);
    cornix_rgbled_battery_sample(0); indicate_battery();
    assert(last_color == 2 && last_pattern.type == ANIM_PULSE && last_persistent);
    cornix_rgbled_battery_sample(100); indicate_battery();
    assert(last_color == 2 && last_pattern.type == ANIM_STATIC && !last_persistent && last_duration == 2000);

    /* 9. Sampling while idle updates only the cache; it cannot enqueue or light indicators. */
    reset(); current_activity_state = ZMK_ACTIVITY_IDLE; sampled = 0;
    assert(zmk_battery_update(&battery_device) == 0 && get_local_battery_level() == 0);
    assert(indications == 0 && queued == 0);
    current_activity_state = ZMK_ACTIVITY_ACTIVE; indicate_battery();
    assert(last_color == 1 && last_pattern.type == ANIM_PULSE);

    /* 10. Every valid percentage, including both endpoints, keeps the existing color thresholds. */
    reset();
    for (int level = 0; level <= 100; level++) {
        cornix_rgbled_battery_sample(level); assert(get_local_battery_level() == level);
        indicate_battery();
        int expected = level >= 80 ? 2 : level >= 20 ? 3 : 1;
        assert(last_color == expected);
        assert(last_pattern.type == (level <= 5 ? ANIM_PULSE : ANIM_STATIC));
    }
    assert(fetches == 0 && channel_reads == 0);

    /* 11. A genuinely read-only shared event cannot be modified by the LED listener. */
    reset();
    static const zmk_event_t immutable_event = {.kind = 1, .battery = {.state_of_charge = 0}};
    assert(led_battery_listener_cb(&immutable_event) == 0);
    assert(immutable_event.battery.state_of_charge == 0 && queued == 1);
    static const zmk_event_t invalid_event = {.kind = 1, .battery = {.state_of_charge = 255}};
    assert(led_battery_listener_cb(&invalid_event) == 0 && queued == 1);

    /* 12. USB changes synchronize only private smoothing; valid zero never waits for nonzero. */
    reset(); cornix_rgbled_battery_sample(0); usb_powered = true;
    const zmk_event_t usb_event = {.kind = 2};
    assert(led_battery_listener_cb(&usb_event) == 0);
    assert(led_battery_filter.last_notified == 0 && last_color == 2 && fetches == 0);
    usb_powered = false; assert(led_battery_listener_cb(&usb_event) == 0);
    assert(last_color == 1 && get_local_battery_level() == 0 && fetches == 0);

    puts("RGB battery: 12 lifecycle and isolation cases passed");
    return 0;
#endif
}

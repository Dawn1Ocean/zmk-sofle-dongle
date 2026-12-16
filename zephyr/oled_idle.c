/* Local OLED-only inactivity timer. No changes to BLE or device sleep. */
#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/devicetree.h>
#include <zephyr/drivers/display.h>
#include <zephyr/sys/atomic.h>
#include <zmk/display.h>
#include <zmk/event_manager.h>
#include <zmk/events/position_state_changed.h>
#include <zmk/events/sensor_event.h>

#define OLED_TIMEOUT K_MINUTES(30)
static const struct device *oled = DEVICE_DT_GET(DT_CHOSEN(zephyr_display));
static atomic_t blanked;
static void blank_cb(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(blank_work, blank_cb);
static void wake_cb(struct k_work *work) {
    if (zmk_display_is_initialized() && atomic_get(&blanked)) {
        if (display_blanking_off(oled) == 0) { atomic_clear(&blanked); }
    }
    k_work_reschedule_for_queue(zmk_display_work_q(), &blank_work, OLED_TIMEOUT);
}
static K_WORK_DEFINE(wake_work, wake_cb);
static void blank_cb(struct k_work *work) {
    if (zmk_display_is_initialized() && device_is_ready(oled)) {
        if (display_blanking_on(oled) == 0) { atomic_set(&blanked, 1); }
    } else {
        k_work_reschedule_for_queue(zmk_display_work_q(), &blank_work, K_SECONDS(1));
    }
}
static int oled_activity(const zmk_event_t *eh) {
    if (zmk_display_is_initialized()) {
        k_work_submit_to_queue(zmk_display_work_q(), &wake_work);
    }
    return ZMK_EV_EVENT_BUBBLE;
}
ZMK_LISTENER(cornix_oled_activity, oled_activity);
ZMK_SUBSCRIPTION(cornix_oled_activity, zmk_position_state_changed);
ZMK_SUBSCRIPTION(cornix_oled_activity, zmk_sensor_event);
/* Start the timer even if no key has been pressed since boot. */
static void boot_cb(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(boot_work, boot_cb);
static void boot_cb(struct k_work *work) {
    if (!zmk_display_is_initialized()) {
        k_work_reschedule(&boot_work, K_SECONDS(1));
        return;
    }
    k_work_submit_to_queue(zmk_display_work_q(), &wake_work);
}
#include <zephyr/init.h>
static int oled_idle_init(void) {
    k_work_schedule(&boot_work, K_SECONDS(1));
    return 0;
}
SYS_INIT(oled_idle_init, APPLICATION, CONFIG_APPLICATION_INIT_PRIORITY);

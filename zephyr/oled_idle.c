/* OLED-only timeout, independent of persisted keyboard activity settings. */
#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/devicetree.h>
#include <zephyr/drivers/display.h>
#include <zephyr/init.h>
#include <zephyr/sys/atomic.h>
#include <cornix/display_idle.h>
#include <zmk/display.h>
#include <zmk/event_manager.h>
#include <zmk/events/position_state_changed.h>
#include <zmk/events/sensor_event.h>

BUILD_ASSERT(!IS_ENABLED(CONFIG_ZMK_DISPLAY_BLANK_ON_IDLE),
             "Cornix OLED timeout must remain independent of ZMK activity blanking");

#define OLED_TIMEOUT_MS (30U * 60U * 1000U)
static const struct device *oled = DEVICE_DT_GET(DT_CHOSEN(zephyr_display));

/* Input callbacks may run elsewhere; all panel/timer state stays on display q. */
static atomic_t last_activity_ms;
static bool blanked;
static void blank_cb(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(blank_work, blank_cb);
static void wake_cb(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(wake_work, wake_cb);

static uint32_t idle_ms(void) {
    uint32_t last = (uint32_t)atomic_get(&last_activity_ms);
    return k_uptime_get_32() - last;
}

static void schedule_blank(uint32_t inactive_ms) {
    uint32_t remaining_ms =
        inactive_ms < OLED_TIMEOUT_MS ? OLED_TIMEOUT_MS - inactive_ms : 0U;
    k_work_reschedule_for_queue(zmk_display_work_q(), &blank_work, K_MSEC(remaining_ms));
}

static void wake_cb(struct k_work *work) {
    uint32_t inactive_ms = idle_ms();
    if (blanked && inactive_ms >= OLED_TIMEOUT_MS) {
        /* An old failed-wake retry must not wake a screen that is idle again. */
        return;
    }
    if (!zmk_display_is_initialized() || !device_is_ready(oled)) {
        k_work_reschedule_for_queue(zmk_display_work_q(), &wake_work, K_SECONDS(1));
        return;
    }
    if (blanked) {
        if (display_blanking_off(oled) != 0) {
            k_work_reschedule_for_queue(zmk_display_work_q(), &wake_work, K_SECONDS(1));
            return;
        }
        blanked = false;
        cornix_display_resume_updates();
    }
    /* Ordinary typing only extends the deadline; it does not restart LVGL. */
    schedule_blank(idle_ms());
}

static void blank_cb(struct k_work *work) {
    uint32_t inactive_ms = idle_ms();
    if (inactive_ms < OLED_TIMEOUT_MS) {
        /* A key may arrive after this expired work was already queued. */
        schedule_blank(inactive_ms);
        return;
    }
    if (blanked) {
        return;
    }
    if (!zmk_display_is_initialized() || !device_is_ready(oled) ||
        display_blanking_on(oled) != 0) {
        k_work_reschedule_for_queue(zmk_display_work_q(), &blank_work, K_SECONDS(1));
        return;
    }
    blanked = true;
    cornix_display_pause_updates();
}

static int oled_activity(const zmk_event_t *eh) {
    atomic_set(&last_activity_ms, (atomic_val_t)k_uptime_get_32());
    if (zmk_display_is_initialized()) {
        k_work_reschedule_for_queue(zmk_display_work_q(), &wake_work, K_NO_WAIT);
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
    k_work_reschedule_for_queue(zmk_display_work_q(), &wake_work, K_NO_WAIT);
}
static int oled_idle_init(void) {
    atomic_set(&last_activity_ms, (atomic_val_t)k_uptime_get_32());
    k_work_schedule(&boot_work, K_SECONDS(1));
    return 0;
}
SYS_INIT(oled_idle_init, APPLICATION, CONFIG_APPLICATION_INIT_PRIORITY);


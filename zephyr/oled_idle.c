/* OLED-only dim/blank deadlines, independent of saved keyboard idle settings. */
#include <zephyr/kernel.h>
#include <zephyr/device.h>
#include <zephyr/devicetree.h>
#include <zephyr/drivers/display.h>
#include <zephyr/init.h>
#include <zephyr/sys/atomic.h>
#include <cornix/display_idle.h>
#include <cornix/oled_shift.h>
#include <zmk/display.h>
#include <zmk/event_manager.h>
#include <zmk/events/position_state_changed.h>
#include <zmk/events/sensor_event.h>

BUILD_ASSERT(!IS_ENABLED(CONFIG_ZMK_DISPLAY_BLANK_ON_IDLE),
             "Cornix OLED timeout must remain independent of ZMK activity blanking");

#define OLED_TIMEOUT_MS (CONFIG_CORNIX_OLED_BLANK_AFTER_SECONDS * 1000U)
#if IS_ENABLED(CONFIG_CORNIX_OLED_DIM)
#define OLED_DIM_MS (CONFIG_CORNIX_OLED_DIM_AFTER_SECONDS * 1000U)
BUILD_ASSERT(CONFIG_CORNIX_OLED_DIM_AFTER_SECONDS < CONFIG_CORNIX_OLED_BLANK_AFTER_SECONDS,
             "OLED dimming must precede blanking");
BUILD_ASSERT(CONFIG_CORNIX_OLED_DIM_CONTRAST < CONFIG_CORNIX_OLED_NORMAL_CONTRAST,
             "OLED dim contrast must be below normal contrast");
#endif

static const struct device *oled = DEVICE_DT_GET(DT_CHOSEN(zephyr_display));

/* Only the timestamp crosses threads; panel and LVGL state stay on display q. */
static atomic_t last_activity_ms;
static bool blanked;
static bool panel_state_unknown;
static int applied_contrast = -1;
enum oled_mode { OLED_NORMAL, OLED_DIM, OLED_OFF };
static void state_cb(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(state_work, state_cb);

static uint32_t idle_ms(void) {
    uint32_t last = (uint32_t)atomic_get(&last_activity_ms);
    return k_uptime_get_32() - last;
}

static enum oled_mode wanted_mode(uint32_t inactive_ms) {
    if (inactive_ms >= OLED_TIMEOUT_MS) {
        return OLED_OFF;
    }
#if IS_ENABLED(CONFIG_CORNIX_OLED_DIM)
    if (inactive_ms >= OLED_DIM_MS) {
        return OLED_DIM;
    }
#endif
    return OLED_NORMAL;
}

static uint32_t next_transition_ms(uint32_t inactive_ms) {
#if IS_ENABLED(CONFIG_CORNIX_OLED_DIM)
    if (inactive_ms < OLED_DIM_MS) {
        return OLED_DIM_MS - inactive_ms;
    }
#endif
    return inactive_ms < OLED_TIMEOUT_MS ? OLED_TIMEOUT_MS - inactive_ms : 0U;
}

static void schedule_state(uint32_t delay_ms) {
    k_work_reschedule_for_queue(zmk_display_work_q(), &state_work, K_MSEC(delay_ms));
}

static void schedule_observed(uint32_t delay_ms, uint32_t observed_activity_ms) {
    schedule_state(delay_ms);
    /* Do not overwrite a key's immediate work with a deadline based on old input. */
    if ((uint32_t)atomic_get(&last_activity_ms) != observed_activity_ms) {
        schedule_state(0U);
    }
}

/* A retry never extends a deadline, and every retry re-evaluates fresh input. */
static void retry_state(enum oled_mode attempted) {
    uint32_t observed_activity_ms = (uint32_t)atomic_get(&last_activity_ms);
    uint32_t inactive_ms = k_uptime_get_32() - observed_activity_ms;
    if (wanted_mode(inactive_ms) != attempted) {
        schedule_state(0U);
        return;
    }
    uint32_t until_transition = next_transition_ms(inactive_ms);
    uint32_t delay_ms =
        until_transition > 0U && until_transition < 1000U ? until_transition : 1000U;
    schedule_observed(delay_ms, observed_activity_ms);
}

static void state_cb(struct k_work *work) {
    uint32_t inactive_ms = idle_ms();
    enum oled_mode wanted = wanted_mode(inactive_ms);

    /* A stale queued callback must not poll, write contrast or wake an idle panel. */
    if (blanked && !panel_state_unknown && wanted == OLED_OFF) {
        return;
    }
    if (!zmk_display_is_initialized() || !device_is_ready(oled)) {
        retry_state(wanted);
        return;
    }
    if (wanted == OLED_OFF) {
        if (display_blanking_on(oled) != 0) {
            panel_state_unknown = true;
            applied_contrast = -1;
            retry_state(wanted);
            return;
        }
        blanked = true;
        panel_state_unknown = false;
        applied_contrast = -1;
        cornix_oled_shift_pause();
        cornix_display_pause_updates();
        /* Input may arrive during the hardware command, before the pause. */
        if (wanted_mode(idle_ms()) != OLED_OFF) {
            schedule_state(0U);
        }
        return;
    }
    if (blanked || panel_state_unknown) {
        if (display_blanking_off(oled) != 0) {
            panel_state_unknown = true;
            applied_contrast = -1;
            retry_state(wanted);
            return;
        }
        if (blanked) {
            cornix_oled_shift_resume();
            cornix_display_resume_updates();
        }
        blanked = false;
        panel_state_unknown = false;
        applied_contrast = -1;
    }

    uint8_t target_contrast = CONFIG_CORNIX_OLED_NORMAL_CONTRAST;
#if IS_ENABLED(CONFIG_CORNIX_OLED_DIM)
    if (wanted == OLED_DIM) {
        target_contrast = CONFIG_CORNIX_OLED_DIM_CONTRAST;
    }
#endif
    if (applied_contrast != target_contrast) {
        if (display_set_contrast(oled, target_contrast) != 0) {
            /* A bus error may leave an uncertain value; restore it on fresh input too. */
            applied_contrast = -1;
            retry_state(wanted);
            return;
        }
        applied_contrast = target_contrast;
    }

    uint32_t observed_activity_ms = (uint32_t)atomic_get(&last_activity_ms);
    inactive_ms = k_uptime_get_32() - observed_activity_ms;
    if (wanted_mode(inactive_ms) != wanted) {
        schedule_state(0U);
    } else {
        schedule_observed(next_transition_ms(inactive_ms), observed_activity_ms);
    }
}

static int oled_activity(const zmk_event_t *eh) {
    atomic_set(&last_activity_ms, (atomic_val_t)k_uptime_get_32());
    if (zmk_display_is_initialized()) {
        schedule_state(0U);
    }
    return ZMK_EV_EVENT_BUBBLE;
}
ZMK_LISTENER(cornix_oled_activity, oled_activity);
ZMK_SUBSCRIPTION(cornix_oled_activity, zmk_position_state_changed);
ZMK_SUBSCRIPTION(cornix_oled_activity, zmk_sensor_event);

/* Start the deadlines even if no key has been pressed since boot. */
static void boot_cb(struct k_work *work);
static K_WORK_DELAYABLE_DEFINE(boot_work, boot_cb);
static void boot_cb(struct k_work *work) {
    if (!zmk_display_is_initialized()) {
        k_work_reschedule(&boot_work, K_SECONDS(1));
        return;
    }
    schedule_state(0U);
}
static int oled_idle_init(void) {
    atomic_set(&last_activity_ms, (atomic_val_t)k_uptime_get_32());
    k_work_schedule(&boot_work, K_SECONDS(1));
    return 0;
}
SYS_INIT(oled_idle_init, APPLICATION, CONFIG_APPLICATION_INIT_PRIORITY);

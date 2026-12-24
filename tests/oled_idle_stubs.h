#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stddef.h>

#define CONFIG_ARCH_POSIX 0
#define CONFIG_ZMK_DISPLAY_BLANK_ON_IDLE 0
#define CONFIG_ZMK_DISPLAY_TICK_PERIOD_MS 10
#define CONFIG_CORNIX_OLED_BLANK_AFTER_SECONDS 1800
#define CONFIG_CORNIX_OLED_DIM_AFTER_SECONDS 120
#define CONFIG_CORNIX_OLED_DIM_CONTRAST 32
#define CONFIG_CORNIX_OLED_NORMAL_CONTRAST 128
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
static int on_error, off_error, contrast_error;
static unsigned on_calls, off_calls, contrast_calls, lv_calls;
static uint8_t last_contrast;
static bool shift_paused;
static unsigned shift_pauses, shift_resumes;
static bool input_during_on, input_during_off, input_during_contrast;
static bool input_during_schedule;
static bool panel_lit, on_took_effect_on_error, off_took_effect_on_error;
static uint32_t io_advance_ms;
static int oled_activity(const zmk_event_t *event);

static uint32_t k_uptime_get_32(void) { return now_ms; }
static atomic_val_t atomic_get(const atomic_t *value) { return *value; }
static void atomic_set(atomic_t *value, atomic_val_t next) { *value = next; }
static bool zmk_display_is_initialized(void) { return display_initialized; }
static bool device_is_ready(const struct device *device) { return device_ready; }
static struct k_work_q *zmk_display_work_q(void) { return &fake_display_queue; }
static void simulate_io(bool *inject_input) {
    now_ms += io_advance_ms;
    io_advance_ms = 0;
    if (*inject_input) {
        *inject_input = false;
        oled_activity(NULL);
    }
}
static int display_blanking_on(const struct device *device) {
    on_calls++;
    if (on_error == 0 || on_took_effect_on_error) {
        panel_lit = false;
    }
    simulate_io(&input_during_on);
    return on_error;
}
static int display_blanking_off(const struct device *device) {
    off_calls++;
    if (off_error == 0 || off_took_effect_on_error) {
        panel_lit = true;
    }
    simulate_io(&input_during_off);
    return off_error;
}
static int display_set_contrast(const struct device *device, uint8_t contrast) {
    contrast_calls++;
    last_contrast = contrast;
    simulate_io(&input_during_contrast);
    return contrast_error;
}
static void cornix_oled_shift_pause(void) { shift_paused = true; shift_pauses++; }
static void cornix_oled_shift_resume(void) { shift_paused = false; shift_resumes++; }
static void lv_task_handler(void) { lv_calls++; }
static void k_timer_stop(struct k_timer *timer) { timer->running = false; timer->stops++; }
static void k_timer_start(struct k_timer *timer, uint32_t delay, uint32_t period) {
    assert(delay == 10 && period == 10);
    timer->running = true;
    timer->starts++;
}
static int k_work_reschedule_for_queue(struct k_work_q *queue,
                                      struct k_work_delayable *work, uint32_t delay) {
    if (delay > 0 && input_during_schedule) {
        input_during_schedule = false;
        oled_activity(NULL);
    }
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

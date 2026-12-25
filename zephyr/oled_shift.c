/* Discrete OLED pixel shifting; runs only through the existing LVGL handler. */
#include <stdint.h>
#include <zephyr/devicetree.h>
#include <zephyr/sys/util.h>
#include <cornix/oled_shift.h>

#define OLED_WIDTH 128 /* keep content within the 128 visible columns; existing overlay reports 129 */
#define OLED_HEIGHT 64
#define SHIFT_MARGIN 1
#define SHIFT_INTERVAL_MS (CONFIG_CORNIX_OLED_SHIFT_INTERVAL_SECONDS * 1000U)

BUILD_ASSERT((DT_PROP(DT_CHOSEN(zephyr_display), width) == OLED_WIDTH ||
                  DT_PROP(DT_CHOSEN(zephyr_display), width) == OLED_WIDTH + 1) &&
                 DT_PROP(DT_CHOSEN(zephyr_display), height) == OLED_HEIGHT,
             "Sofle pixel-shift layout requires the reviewed 128x64 panel (129 configured columns allowed)");
BUILD_ASSERT(CONFIG_CORNIX_OLED_SHIFT_INTERVAL_SECONDS > 0 &&
                 CONFIG_CORNIX_OLED_SHIFT_INTERVAL_SECONDS <= UINT32_MAX / 1000U,
             "Cornix pixel-shift interval must fit the LVGL millisecond timer");

static const struct {
    int8_t x;
    int8_t y;
} shift_positions[] = {
    {-1, -1}, {0, -1}, {1, -1}, {1, 0},
    {1, 1},   {0, 1},  {-1, 1}, {-1, 0},
};

static lv_obj_t *shift_content;
static lv_timer_t *shift_timer;
static unsigned int next_position;
static bool shift_paused;

static void shift_step(lv_timer_t *timer) {
    (void)timer;
    if (shift_paused || shift_content == NULL) {
        return;
    }

    /* Relative to the initial (1,1), every displacement is at most one pixel. */
    lv_obj_set_pos(shift_content, SHIFT_MARGIN + shift_positions[next_position].x,
                   SHIFT_MARGIN + shift_positions[next_position].y);
    next_position = (next_position + 1U) % ARRAY_SIZE(shift_positions);
}

lv_obj_t *cornix_oled_shift_create(lv_obj_t *screen) {
    /* The pinned status screen is created once; avoid duplicate LVGL timers. */
    if (shift_content != NULL) {
        return shift_content;
    }

    lv_obj_t *content = lv_obj_create(screen);
    if (content == NULL) {
        /* The legacy SH1106 overlay reports 129 columns but only 128 are visible.
         * Even when allocation fails, align the static fallback within those columns. */
        lv_obj_set_size(screen, OLED_WIDTH, OLED_HEIGHT);
        return screen;
    }

    /* A transparent, borderless parent inherits the existing text styles. */
    lv_obj_remove_style_all(content);
    lv_obj_set_style_pad_all(content, 0, LV_PART_MAIN);
    lv_obj_set_style_border_width(content, 0, LV_PART_MAIN);
    lv_obj_set_style_bg_opa(content, LV_OPA_TRANSP, LV_PART_MAIN);
    lv_obj_set_size(content, OLED_WIDTH - 2 * SHIFT_MARGIN,
                    OLED_HEIGHT - 2 * SHIFT_MARGIN);
    lv_obj_set_pos(content, SHIFT_MARGIN, SHIFT_MARGIN);
    lv_obj_clear_flag(content, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_scrollbar_mode(content, LV_SCROLLBAR_MODE_OFF);

    /* Root padding or automatic scrolling must not alter the physical margin. */
    lv_obj_set_style_pad_all(screen, 0, LV_PART_MAIN);
    lv_obj_set_style_border_width(screen, 0, LV_PART_MAIN);
    lv_obj_clear_flag(screen, LV_OBJ_FLAG_SCROLLABLE);
    lv_obj_set_scrollbar_mode(screen, LV_SCROLLBAR_MODE_OFF);
    lv_obj_update_layout(content);

    shift_content = content;
    next_position = 0;
    shift_timer = lv_timer_create(shift_step, SHIFT_INTERVAL_MS, NULL);
    if (shift_timer != NULL && shift_paused) {
        lv_timer_pause(shift_timer);
    }
    /* Allocation failure leaves a static, fully readable centered layout. */
    return content;
}

void cornix_oled_shift_pause(void) {
    if (shift_paused) {
        return;
    }
    shift_paused = true;
    if (shift_timer != NULL) {
        lv_timer_pause(shift_timer);
    }
}

void cornix_oled_shift_resume(void) {
    if (!shift_paused) {
        return;
    }
    shift_paused = false;
    if (shift_timer != NULL) {
        /* No expired interval is replayed after a long blanked period. */
        lv_timer_reset(shift_timer);
        lv_timer_resume(shift_timer);
    }
}

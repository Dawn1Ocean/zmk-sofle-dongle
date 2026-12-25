#pragma once

#include <zephyr/sys/util.h>

#if IS_ENABLED(CONFIG_CORNIX_OLED_SHIFT)
#include <lvgl.h>

/*
 * All calls belong to the ZMK display work queue. The custom status screen
 * creates its content once. Pause only after successful panel blanking; resume
 * only after successful waking, before restarting the display tick.
 */
lv_obj_t *cornix_oled_shift_create(lv_obj_t *screen);
void cornix_oled_shift_pause(void);
void cornix_oled_shift_resume(void);
#else
static inline void cornix_oled_shift_pause(void) {}
static inline void cornix_oled_shift_resume(void) {}
#endif

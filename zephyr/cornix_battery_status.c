/*
 * Copyright (c) 2024 The ZMK Contributors
 * SPDX-License-Identifier: MIT
 *
 * cornix-local: verified half identity and battery status
 * Replaces only the pinned dongle display's battery widget.
 */
#include <stdio.h>
#include <zephyr/kernel.h>
#include <zmk/display.h>
#include <zmk/event_manager.h>
#include <zmk/events/usb_conn_state_changed.h>
#include <zmk/usb.h>
#include <cornix/half_status.h>
#include "battery_status.h"

#if IS_ENABLED(CONFIG_ZMK_DONGLE_DISPLAY_DONGLE_BATTERY)
#define SOURCE_OFFSET 1
#else
#define SOURCE_OFFSET 0
#endif
#define ROW_COUNT (CORNIX_HALF_COUNT + SOURCE_OFFSET)
#define BUFFER_SIZE                                                                            \
    LV_CANVAS_BUF_SIZE(5, 8, LV_COLOR_FORMAT_GET_BPP(LV_COLOR_FORMAT_L8), LV_DRAW_BUF_STRIDE_ALIGN)

static sys_slist_t widgets = SYS_SLIST_STATIC_INIT(&widgets);
static struct {
    lv_obj_t *symbol;
    lv_obj_t *label;
} battery_objects[ROW_COUNT];
static lv_color_t battery_image_buffer[ROW_COUNT][BUFFER_SIZE];

struct battery_state {
    struct cornix_half_status_snapshot status;
    bool usb_present;
};

/* Keep the upstream battery glyph and USB-power outline. */
static void draw_battery(lv_obj_t *canvas, uint8_t level, bool usb_present) {
    lv_canvas_fill_bg(canvas, lv_color_black(), LV_OPA_COVER);
    lv_layer_t layer;
    lv_canvas_init_layer(canvas, &layer);
    lv_draw_rect_dsc_t rect_fill_dsc;
    lv_draw_rect_dsc_init(&rect_fill_dsc);
    rect_fill_dsc.bg_color = lv_color_white();
    if (usb_present) {
        rect_fill_dsc.bg_opa = LV_OPA_TRANSP;
        rect_fill_dsc.border_color = lv_color_white();
        rect_fill_dsc.border_width = 1;
    }
    lv_canvas_set_px(canvas, 0, 0, lv_color_white(), LV_OPA_COVER);
    lv_canvas_set_px(canvas, 4, 0, lv_color_white(), LV_OPA_COVER);
    lv_area_t rect_coords;
    bool rect_draw = true;
    if (level <= 10 || usb_present) {
        rect_coords = (lv_area_t){1, 2, 3, 6};
    } else if (level <= 30) {
        rect_coords = (lv_area_t){1, 2, 3, 5};
    } else if (level <= 50) {
        rect_coords = (lv_area_t){1, 2, 3, 4};
    } else if (level <= 70) {
        rect_coords = (lv_area_t){1, 2, 3, 3};
    } else if (level <= 90) {
        rect_coords = (lv_area_t){1, 2, 3, 2};
    } else {
        rect_draw = false;
    }
    if (rect_draw) {
        lv_draw_rect(&layer, &rect_fill_dsc, &rect_coords);
    }
    lv_canvas_finish_layer(canvas, &layer);
}

static void set_row(unsigned int row, const char *text, bool known, uint8_t level,
                    bool usb_present, bool warning) {
    lv_obj_t *label = battery_objects[row].label;
    lv_obj_t *symbol = battery_objects[row].symbol;
    lv_label_set_text(label, text);
    /* Static warning: no timer, no screen wakeup, no repeated animation. */
    lv_obj_set_style_bg_color(label, lv_color_black(), LV_PART_MAIN);
    lv_obj_set_style_bg_opa(label, warning ? LV_OPA_COVER : LV_OPA_TRANSP, LV_PART_MAIN);
    lv_obj_set_style_text_color(label, warning ? lv_color_white() : lv_color_black(), LV_PART_MAIN);
    if (known || usb_present) {
        draw_battery(symbol, level, usb_present);
        lv_obj_clear_flag(symbol, LV_OBJ_FLAG_HIDDEN);
    } else {
        lv_obj_add_flag(symbol, LV_OBJ_FLAG_HIDDEN);
    }
}

static void battery_status_update_cb(struct battery_state state) {
    char text[8];
#if SOURCE_OFFSET
    if (state.status.dongle_battery_known) {
        snprintf(text, sizeof(text), "D %3u%%", state.status.dongle_battery);
    } else {
        snprintf(text, sizeof(text), "D  --%%");
    }
    set_row(0, text, state.status.dongle_battery_known, state.status.dongle_battery,
            state.usb_present, false);
#endif
    for (unsigned int i = 0; i < CORNIX_HALF_COUNT; i++) {
        struct cornix_half_view row = state.status.halves[i];
        char side = i == 0 ? 'L' : 'R';
        switch (row.state) {
        case CORNIX_HALF_READY:
            snprintf(text, sizeof(text), "%c%c%3u%%", side, row.low ? '!' : ' ', row.battery);
            break;
        case CORNIX_HALF_WAIT_BATTERY:
            snprintf(text, sizeof(text), "%c  --%%", side);
            break;
        case CORNIX_HALF_OFFLINE:
            snprintf(text, sizeof(text), "%c  OFF", side);
            break;
        case CORNIX_HALF_CONFLICT:
            snprintf(text, sizeof(text), "%c  ERR", side);
            break;
        default:
            snprintf(text, sizeof(text), "%c    ?", side);
            break;
        }
        set_row(i + SOURCE_OFFSET, text, row.state == CORNIX_HALF_READY, row.battery, false,
                row.low || row.state == CORNIX_HALF_CONFLICT);
    }
}

static struct battery_state battery_status_get_state(const zmk_event_t *eh) {
    struct battery_state state = {0};
    cornix_half_status_snapshot(&state.status);
#if IS_ENABLED(CONFIG_USB_DEVICE_STACK)
    state.usb_present = zmk_usb_is_powered();
#endif
    return state;
}

ZMK_DISPLAY_WIDGET_LISTENER(widget_dongle_battery_status, struct battery_state,
                            battery_status_update_cb, battery_status_get_state)
ZMK_SUBSCRIPTION(widget_dongle_battery_status, cornix_half_status_changed);
#if IS_ENABLED(CONFIG_USB_DEVICE_STACK)
ZMK_SUBSCRIPTION(widget_dongle_battery_status, zmk_usb_conn_state_changed);
#endif

int zmk_widget_dongle_battery_status_init(struct zmk_widget_dongle_battery_status *widget,
                                         lv_obj_t *parent) {
    widget->obj = lv_obj_create(parent);
    /* Six fixed-font characters plus the original 5px icon; same three row heights. */
    lv_obj_set_size(widget->obj, 64, ROW_COUNT * 10);
    lv_obj_set_style_pad_all(widget->obj, 0, LV_PART_MAIN);
    lv_obj_set_style_border_width(widget->obj, 0, LV_PART_MAIN);
    lv_obj_clear_flag(widget->obj, LV_OBJ_FLAG_SCROLLABLE);
    for (unsigned int i = 0; i < ROW_COUNT; i++) {
        lv_obj_t *canvas = lv_canvas_create(widget->obj);
        lv_obj_t *label = lv_label_create(widget->obj);
        lv_canvas_set_buffer(canvas, battery_image_buffer[i], 5, 8, LV_COLOR_FORMAT_L8);
        lv_obj_align(canvas, LV_ALIGN_TOP_RIGHT, 0, i * 10);
        lv_obj_align(label, LV_ALIGN_TOP_RIGHT, -7, i * 10);
        battery_objects[i].symbol = canvas;
        battery_objects[i].label = label;
    }
    sys_slist_append(&widgets, &widget->node);
    widget_dongle_battery_status_init();
    return 0;
}

lv_obj_t *zmk_widget_dongle_battery_status_obj(struct zmk_widget_dongle_battery_status *widget) {
    return widget->obj;
}

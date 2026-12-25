/*
 * Host model for the actual oled_shift.c and checked custom_status_screen.c.
 * LVGL object boxes and timer calls are modeled; this is not a raster renderer
 * or a physical OLED burn-in / current measurement.
 */
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <string.h>

#ifndef TEST_SHIFT_ENABLED
#define TEST_SHIFT_ENABLED 1
#endif
#ifndef TEST_PANEL_WIDTH
#define TEST_PANEL_WIDTH 128
#endif
#define CONFIG_CORNIX_OLED_SHIFT TEST_SHIFT_ENABLED
#define CONFIG_CORNIX_OLED_SHIFT_INTERVAL_SECONDS 120
#define CONFIG_ZMK_BATTERY 1
#define CONFIG_ZMK_DONGLE_DISPLAY_LAYER 1
#define CONFIG_ZMK_DONGLE_DISPLAY_MODIFIERS 1
#define CONFIG_ZMK_HID_INDICATORS 1
#define CONFIG_ZMK_DONGLE_DISPLAY_BONGO_CAT 1
#define CONFIG_ZMK_DONGLE_DISPLAY_WPM 0
#define CONFIG_ZMK_LOG_LEVEL 0
#define IS_ENABLED(value) (value)
#define BUILD_ASSERT(value, message) _Static_assert(value, message)
#define ARRAY_SIZE(value) (sizeof(value) / sizeof((value)[0]))
#define DT_CHOSEN(name) 0
#define DT_PROP(node, property) PANEL_##property
#define PANEL_width TEST_PANEL_WIDTH
#define PANEL_height 64
#define LOG_MODULE_DECLARE(name, level)

enum {
    LV_PART_MAIN, LV_OPA_TRANSP, LV_OPA_COVER,
    LV_OBJ_FLAG_SCROLLABLE = 16, LV_SCROLLBAR_MODE_OFF = 32,
    LV_ALIGN_TOP_LEFT, LV_ALIGN_TOP_RIGHT, LV_ALIGN_BOTTOM_LEFT,
    LV_ALIGN_BOTTOM_RIGHT, LV_ALIGN_OUT_RIGHT_MID, LV_ALIGN_OUT_TOP_LEFT,
};
typedef struct lv_obj_t {
    struct lv_obj_t *parent;
    int x, y, width, height, padding, border, background, scrollbar;
    unsigned int flags;
    bool styles_removed;
} lv_obj_t;
typedef struct lv_timer_t {
    void (*callback)(struct lv_timer_t *);
    uint32_t period, last_run;
    bool paused;
} lv_timer_t;
typedef struct { int font, letter_space, line_space; } lv_style_t;

static const int lv_font_unscii_8;
static lv_obj_t objects[32];
static unsigned int object_count;
static lv_timer_t fake_timer;
static uint32_t now_ms;
static unsigned int timer_creates, timer_pauses, timer_resumes, timer_resets;
static unsigned int call_sequence, last_reset_sequence, last_resume_sequence;
static bool fail_container_create, fail_timer_create;

static lv_obj_t *lv_obj_create(lv_obj_t *parent) {
    if (parent != NULL && fail_container_create) {
        fail_container_create = false;
        return NULL;
    }
    assert(object_count < ARRAY_SIZE(objects));
    lv_obj_t *obj = &objects[object_count++];
    *obj = (lv_obj_t){.parent = parent, .flags = LV_OBJ_FLAG_SCROLLABLE};
    if (parent == NULL) {
        obj->width = TEST_PANEL_WIDTH;
        obj->height = 64;
    }
    return obj;
}
static void lv_obj_remove_style_all(lv_obj_t *obj) { obj->styles_removed = true; }
static void lv_obj_set_style_pad_all(lv_obj_t *obj, int value, int part) { obj->padding = value; }
static void lv_obj_set_style_border_width(lv_obj_t *obj, int value, int part) { obj->border = value; }
static void lv_obj_set_style_bg_opa(lv_obj_t *obj, int value, int part) { obj->background = value; }
static void lv_obj_set_size(lv_obj_t *obj, int width, int height) {
    obj->width = width;
    obj->height = height;
}
static void lv_obj_set_pos(lv_obj_t *obj, int x, int y) { obj->x = x; obj->y = y; }
static void lv_obj_clear_flag(lv_obj_t *obj, unsigned flag) { obj->flags &= ~flag; }
static void lv_obj_set_scrollbar_mode(lv_obj_t *obj, int mode) { obj->scrollbar = mode; }
static void lv_obj_update_layout(lv_obj_t *obj) {}
static int lv_color_white(void) { return 1; }
static int lv_color_black(void) { return 0; }
static void lv_style_init(lv_style_t *style) { memset(style, 0, sizeof(*style)); }
static void lv_style_set_bg_color(lv_style_t *style, int value) {}
static void lv_style_set_bg_opa(lv_style_t *style, int value) {}
static void lv_style_set_text_color(lv_style_t *style, int value) {}
static void lv_style_set_text_font(lv_style_t *style, const int *font) { style->font = 8; }
static void lv_style_set_text_letter_space(lv_style_t *style, int value) { style->letter_space = value; }
static void lv_style_set_text_line_space(lv_style_t *style, int value) { style->line_space = value; }
static void lv_obj_add_style(lv_obj_t *obj, lv_style_t *style, int part) {}

static void lv_obj_align(lv_obj_t *obj, int align, int x, int y) {
    assert(obj->parent != NULL);
    int width = obj->parent->width, height = obj->parent->height;
    switch (align) {
    case LV_ALIGN_TOP_LEFT: break;
    case LV_ALIGN_TOP_RIGHT: x += width - obj->width; break;
    case LV_ALIGN_BOTTOM_LEFT: y += height - obj->height; break;
    case LV_ALIGN_BOTTOM_RIGHT: x += width - obj->width; y += height - obj->height; break;
    default: assert(false);
    }
    lv_obj_set_pos(obj, x, y);
}
static void lv_obj_align_to(lv_obj_t *obj, lv_obj_t *base, int align, int x, int y) {
    assert(obj->parent == base->parent);
    x += base->x;
    y += base->y;
    switch (align) {
    case LV_ALIGN_OUT_RIGHT_MID:
        x += base->width;
        y += (base->height - obj->height) / 2;
        break;
    case LV_ALIGN_OUT_TOP_LEFT: y -= obj->height; break;
    case LV_ALIGN_BOTTOM_RIGHT: x += base->width - obj->width; y += base->height - obj->height; break;
    default: assert(false);
    }
    lv_obj_set_pos(obj, x, y);
}
static lv_timer_t *lv_timer_create(void (*callback)(lv_timer_t *), uint32_t period, void *data) {
    timer_creates++;
    if (fail_timer_create) { return NULL; }
    fake_timer = (lv_timer_t){.callback = callback, .period = period, .last_run = now_ms};
    return &fake_timer;
}
static void lv_timer_pause(lv_timer_t *timer) { timer->paused = true; timer_pauses++; }
static void lv_timer_reset(lv_timer_t *timer) {
    timer->last_run = now_ms;
    timer_resets++;
    last_reset_sequence = ++call_sequence;
}
static void lv_timer_resume(lv_timer_t *timer) {
    timer->paused = false;
    timer_resumes++;
    last_resume_sequence = ++call_sequence;
}
static void process_timer(void) {
    if (!fake_timer.paused && fake_timer.callback != NULL &&
        (uint32_t)(now_ms - fake_timer.last_run) >= fake_timer.period) {
        fake_timer.last_run = now_ms;
        fake_timer.callback(&fake_timer);
    }
}

/* Shapes follow the pinned widgets; font rasterization remains a device check. */
#define WIDGET(name, width, height) \
    struct zmk_widget_##name { lv_obj_t *obj; }; \
    static int zmk_widget_##name##_init(struct zmk_widget_##name *widget, lv_obj_t *parent) { \
        widget->obj = lv_obj_create(parent); \
        assert(widget->obj != NULL); \
        lv_obj_set_size(widget->obj, width, height); \
        return 0; \
    } \
    static lv_obj_t *zmk_widget_##name##_obj(struct zmk_widget_##name *widget) { return widget->obj; }
WIDGET(output_status, 34, 18)
WIDGET(dongle_battery_status, 64, 30)
WIDGET(modifiers, 61, 17)
WIDGET(hid_indicators, 53, 8)
/* Start the cat without an image to exercise its late first-animation setup. */
WIDGET(bongo_cat, TEST_SHIFT_ENABLED ? 0 : 50, TEST_SHIFT_ENABLED ? 0 : 26)
WIDGET(layer_status, 50, 8)
WIDGET(wpm_status, 18, 8)

/* CORNIX_OLED_SHIFT_HEADER */
/* CORNIX_OLED_SHIFT_SOURCE */
/* CORNIX_STATUS_SCREEN_SOURCE */

static int absolute_x(lv_obj_t *obj) { return obj->x + (obj->parent ? absolute_x(obj->parent) : 0); }
static int absolute_y(lv_obj_t *obj) { return obj->y + (obj->parent ? absolute_y(obj->parent) : 0); }
static void inside_panel(lv_obj_t *obj) {
    assert(absolute_x(obj) >= 0 && absolute_y(obj) >= 0);
    assert(absolute_x(obj) + obj->width <= 128);
    assert(absolute_y(obj) + obj->height <= 64);
}
static void check_layout(lv_obj_t *parent) {
    lv_obj_t *items[] = {
        output_status_widget.obj, dongle_battery_status_widget.obj,
        modifiers_widget.obj, hid_indicators_widget.obj,
        bongo_cat_widget.obj, layer_status_widget.obj,
    };
    for (unsigned i = 0; i < ARRAY_SIZE(items); i++) {
        assert(items[i]->parent == parent);
        inside_panel(items[i]);
    }
    assert(dongle_battery_status_widget.obj->y + 30 <= bongo_cat_widget.obj->y);
    assert(modifiers_widget.obj->x + 61 <= bongo_cat_widget.obj->x);
    assert(layer_status_widget.obj->x == bongo_cat_widget.obj->x);
    assert(layer_status_widget.obj->y + 8 == bongo_cat_widget.obj->y + 26 + 5);
    assert(global_style.font == 8 && global_style.letter_space == 1 && global_style.line_space == 1);

    /* Six-character 8px glyph cells plus 1px letter space; icon occupies x59..63. */
    const char *battery_text[] = {"D 100%", "L!100%", "R  OFF", "L  ERR", "R  --%", "L    ?"};
    for (unsigned i = 0; i < ARRAY_SIZE(battery_text); i++) {
        int width = (int)strlen(battery_text[i]) * 9 - 1;
        assert(width <= 57);
        assert(64 - 7 - width >= 0);
    }
    /* Long layer strings remain inside the existing 50px scrolling label box. */
    assert(layer_status_widget.obj->width == 50);
}

static void reset_model(uint32_t time) {
    memset(objects, 0, sizeof(objects));
    memset(&fake_timer, 0, sizeof(fake_timer));
    object_count = 0;
    now_ms = time;
    timer_creates = timer_pauses = timer_resumes = timer_resets = 0;
    call_sequence = last_reset_sequence = last_resume_sequence = 0;
    fail_container_create = fail_timer_create = false;
#if TEST_SHIFT_ENABLED
    shift_content = NULL;
    shift_timer = NULL;
    next_position = 0;
    shift_paused = false;
#endif
}

int main(void) {
    reset_model(100);
    lv_obj_t *screen = zmk_display_status_screen();
#if TEST_SHIFT_ENABLED
    /* Centered cold start, no duplicate content/timer, and no automatic scroll. */
    assert(shift_content != screen && shift_content->parent == screen);
    assert(shift_content->x == 1 && shift_content->y == 1);
    assert(shift_content->width == 126 && shift_content->height == 62);
    assert(shift_content->styles_removed && shift_content->padding == 0 && shift_content->border == 0);
    assert(shift_content->background == LV_OPA_TRANSP);
    assert(!(shift_content->flags & LV_OBJ_FLAG_SCROLLABLE));
    assert(!(screen->flags & LV_OBJ_FLAG_SCROLLABLE));
    assert(shift_content->scrollbar == LV_SCROLLBAR_MODE_OFF && screen->scrollbar == LV_SCROLLBAR_MODE_OFF);
    assert(timer_creates == 1 && fake_timer.period == 120000 && !fake_timer.paused);
    unsigned initial_count = object_count;
    assert(cornix_oled_shift_create(screen) == shift_content);
    assert(object_count == initial_count && timer_creates == 1);
    check_layout(shift_content);

    /* Every ring coordinate stays in bounds, including all four extreme corners. */
    static const int expected[8][2] = {{0,0},{1,0},{2,0},{2,1},{2,2},{1,2},{0,2},{0,1}};
    for (unsigned i = 0; i < 16; i++) {
        now_ms += 119999;
        unsigned before = next_position;
        process_timer();
        assert(next_position == before);
        now_ms++;
        process_timer();
        assert(shift_content->x == expected[i % 8][0]);
        assert(shift_content->y == expected[i % 8][1]);
        check_layout(shift_content);
    }

    /* Active resume calls must not starve a timer by resetting its deadline. */
    now_ms += 60000;
    cornix_oled_shift_resume();
    assert(timer_resets == 0 && timer_resumes == 0);
    now_ms += 60000;
    process_timer();
    assert(next_position == 1);

    /* Blanking pauses once; a late callback and hours of downtime cannot move. */
    cornix_oled_shift_pause();
    cornix_oled_shift_pause();
    assert(fake_timer.paused && timer_pauses == 1);
    int saved_x = shift_content->x, saved_y = shift_content->y;
    unsigned saved_next = next_position;
    now_ms += 12U * 60U * 60U * 1000U;
    process_timer();
    shift_step(&fake_timer);
    assert(shift_content->x == saved_x && shift_content->y == saved_y && next_position == saved_next);

    /* Wake keeps position, resets before resuming, and waits one full interval. */
    cornix_oled_shift_resume();
    assert(!fake_timer.paused && timer_resets == 1 && timer_resumes == 1);
    assert(last_reset_sequence < last_resume_sequence);
    process_timer();
    assert(next_position == saved_next);
    now_ms += 119999;
    process_timer();
    assert(next_position == saved_next);
    now_ms++;
    process_timer();
    assert(next_position == (saved_next + 1) % 8);
    check_layout(shift_content);

    /* Calls made before creation are safe and a preexisting pause is honored. */
    reset_model(0);
    cornix_oled_shift_pause();
    screen = zmk_display_status_screen();
    assert(fake_timer.paused && timer_pauses == 1);
    cornix_oled_shift_resume();
    assert(!fake_timer.paused && timer_resets == 1);
    check_layout(shift_content);

    /* Failed timer allocation leaves a static, readable centered layout. */
    reset_model(0);
    fail_timer_create = true;
    screen = zmk_display_status_screen();
    assert(shift_timer == NULL && shift_content->x == 1 && shift_content->y == 1);
    cornix_oled_shift_pause();
    cornix_oled_shift_resume();
    assert(timer_pauses == 0 && timer_resets == 0 && timer_resumes == 0);
    check_layout(shift_content);

    /* Failed container allocation falls back safely without creating a timer. */
    reset_model(0);
    fail_container_create = true;
    screen = zmk_display_status_screen();
    assert(shift_content == NULL && shift_timer == NULL && timer_creates == 0);
    cornix_oled_shift_pause();
    cornix_oled_shift_resume();
    check_layout(screen);

    /* LVGL's wrap-safe elapsed timer model covers the 32-bit clock rollover. */
    reset_model(UINT32_MAX - 100U);
    screen = zmk_display_status_screen();
    now_ms += 120000;
    process_timer();
    assert(shift_content->x == 0 && shift_content->y == 0 && next_position == 1);
    check_layout(shift_content);
    puts("OLED shift C checks passed: lifecycle, ring bounds, layout, blank/wake, allocation, wrap");
#else
    /* Turning the feature off retains the original screen and all positions. */
    assert(object_count == 7 && timer_creates == 0);
    cornix_oled_shift_pause();
    cornix_oled_shift_resume();
    assert(timer_pauses == 0 && timer_resumes == 0 && timer_resets == 0);
    check_layout(screen);
    lv_obj_t *items[] = {output_status_widget.obj, dongle_battery_status_widget.obj,
                        modifiers_widget.obj, hid_indicators_widget.obj,
                        bongo_cat_widget.obj, layer_status_widget.obj};
    for (unsigned i = 0; i < ARRAY_SIZE(items); i++) {
        printf("%d,%d,%d,%d\n", items[i]->x, items[i]->y, items[i]->width, items[i]->height);
    }
#endif
    return 0;
}

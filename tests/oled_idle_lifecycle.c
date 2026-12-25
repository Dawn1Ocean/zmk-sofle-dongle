/* Appended after the actual OLED controller and display hooks by the host test. */
static void run(struct k_work_delayable *work) {
    work->scheduled = false;
    work->work.handler(&work->work);
}

static void reset(uint32_t time) {
    now_ms = time;
    display_initialized = device_ready = true;
    on_error = off_error = contrast_error = 0;
    on_calls = off_calls = contrast_calls = lv_calls = 0;
    last_contrast = 0;
    display_timer = (struct k_timer){.running = true};
    cornix_display_updates_paused = blanked = shift_paused = false;
    panel_state_unknown = false;
    panel_lit = true;
    on_took_effect_on_error = off_took_effect_on_error = false;
    shift_pauses = shift_resumes = 0;
    input_during_on = input_during_off = input_during_contrast = false;
    input_during_schedule = false;
    io_advance_ms = 0;
    applied_contrast = -1;
    boot_work.scheduled = state_work.scheduled = false;
    atomic_set(&last_activity_ms, (atomic_val_t)time);
}

static void expire(void) {
    now_ms += OLED_TIMEOUT_MS;
    run(&state_work);
}

int main(void) {
    const uint32_t first_deadline = CONFIG_CORNIX_OLED_DIM ? 120000U : OLED_TIMEOUT_MS;

    /* Boot waits for initialization, applies one normal value and arms a deadline. */
    reset(100);
    display_initialized = false;
    assert(oled_idle_init() == 0);
    assert(boot_work.scheduled && boot_work.delay == 1000);
    run(&boot_work);
    assert(boot_work.scheduled && !state_work.scheduled);
    display_initialized = true;
    now_ms += 1000;
    run(&boot_work);
    assert(state_work.scheduled && state_work.queue == &fake_display_queue);
    run(&state_work);
    assert(state_work.delay == first_deadline - 1000);
    assert(contrast_calls == 1 && last_contrast == 128 && applied_contrast == 128);
    assert(display_timer.starts == 0 && display_timer.running);

    /* Frequent input extends the deadline without repeated I2C writes or tick resets. */
    reset(0);
    run(&state_work);
    for (unsigned i = 0; i < 20; ++i) {
        now_ms += 5;
        oled_activity(NULL);
        run(&state_work);
        assert(state_work.delay == first_deadline);
    }
    assert(off_calls == 0 && contrast_calls == 1 && display_timer.starts == 0);

    /* Successful blank pauses rendering and shifting; queued callbacks stay silent. */
    reset(0);
    run(&state_work);
    expire();
    assert(on_calls == 1 && blanked && cornix_display_updates_paused && shift_paused);
    assert(!display_timer.running && !state_work.scheduled && shift_pauses == 1);
    display_tick_cb(NULL);
    device_ready = false;
    run(&state_work);
    assert(lv_calls == 0 && contrast_calls == 1 && !state_work.scheduled);

    /* Input wakes once, resumes both timers and restores contrast exactly once. */
    device_ready = true;
    now_ms += 100;
    oled_activity(NULL);
    run(&state_work);
    assert(off_calls == 1 && !blanked && !cornix_display_updates_paused && !shift_paused);
    assert(display_timer.running && display_timer.starts == 1 && shift_resumes == 1);
    assert(contrast_calls == 2 && last_contrast == 128);
    display_tick_cb(NULL);
    assert(lv_calls == 1);
    oled_activity(NULL);
    run(&state_work);
    assert(display_timer.starts == 1 && off_calls == 1 && shift_resumes == 1);

    /* Failed blanking leaves both timers running and retries without losing input. */
    reset(0);
    run(&state_work);
    on_error = -1;
    expire();
    assert(!blanked && !cornix_display_updates_paused && display_timer.running && !shift_paused);
    assert(state_work.scheduled && state_work.delay == 1000);
    oled_activity(NULL);
    run(&state_work);
    assert(on_calls == 1 && state_work.delay == first_deadline);
    on_error = 0;
    expire();
    assert(blanked && !display_timer.running && shift_paused);

    /* Failed wake remains paused, then recovers without requiring another key. */
    off_error = -1;
    oled_activity(NULL);
    run(&state_work);
    assert(blanked && cornix_display_updates_paused && !display_timer.running);
    assert(state_work.scheduled && state_work.delay == 1000 && shift_resumes == 0);
    off_error = 0;
    contrast_error = -1;
    now_ms += 1000;
    run(&state_work);
    assert(!blanked && display_timer.running && !shift_paused);
    assert(display_timer.starts == 1 && shift_resumes == 1 && applied_contrast == -1);
    assert(state_work.delay == 1000);
    contrast_error = 0;
    now_ms += 1000;
    run(&state_work);
    assert(applied_contrast == 128 && state_work.delay == first_deadline - 2000);
    assert(display_timer.starts == 1 && shift_resumes == 1);

    /* Queued timeout after fresh input must neither blank nor dim the panel. */
    reset(0);
    run(&state_work);
    now_ms = OLED_TIMEOUT_MS;
    oled_activity(NULL);
    run(&state_work);
    assert(on_calls == 0 && !blanked && state_work.delay == first_deadline);
    assert(contrast_calls == 1);

    /* A failed-wake retry expires after the input becomes idle, leaving no polling. */
    reset(0);
    expire();
    off_error = -1;
    oled_activity(NULL);
    run(&state_work);
    assert(off_calls == 1 && state_work.scheduled);
    now_ms += OLED_TIMEOUT_MS;
    run(&state_work);
    assert(off_calls == 1 && !state_work.scheduled && blanked && shift_paused);

    /* Device-not-ready does not prematurely pause rendering. */
    reset(0);
    device_ready = false;
    expire();
    assert(on_calls == 0 && !blanked && display_timer.running);
    assert(state_work.scheduled && state_work.delay == 1000);
    device_ready = true;
    run(&state_work);
    assert(on_calls == 1 && blanked && !display_timer.running);

    /* A blank command may take effect despite a bus error; fresh input confirms ON. */
    reset(0);
    run(&state_work);
    on_error = -1;
    on_took_effect_on_error = true;
    expire();
    assert(!blanked && panel_state_unknown && !panel_lit && display_timer.running);
    oled_activity(NULL);
    run(&state_work);
    assert(off_calls == 1 && panel_lit && !panel_state_unknown && !blanked);
    assert(applied_contrast == 128 && shift_resumes == 0 && display_timer.starts == 0);

    /* An unblank command may take effect despite error; expired input confirms OFF. */
    reset(0);
    expire();
    off_error = -1;
    off_took_effect_on_error = true;
    oled_activity(NULL);
    run(&state_work);
    assert(blanked && panel_state_unknown && panel_lit && !display_timer.running);
    now_ms += OLED_TIMEOUT_MS;
    run(&state_work);
    assert(blanked && !panel_state_unknown && !panel_lit && on_calls == 2);
    assert(!state_work.scheduled && shift_paused && contrast_calls == 0);

    /* Unsigned uptime subtraction handles wrap while preserving both deadlines. */
    reset(UINT32_MAX - 100U);
    now_ms += 200U;
    run(&state_work);
    assert(on_calls == 0 && state_work.delay == first_deadline - 200U);
    now_ms += OLED_TIMEOUT_MS - 200U;
    run(&state_work);
    assert(on_calls == 1 && blanked && !display_timer.running);

    /* Input received inside a blank command must queue immediate recovery. */
    reset(0);
    input_during_on = true;
    expire();
    assert(blanked && state_work.scheduled && state_work.delay == 0);
    run(&state_work);
    assert(!blanked && off_calls == 1 && applied_contrast == 128);
    assert(state_work.delay == first_deadline);

    /* A failed hardware command must not overwrite concurrent input with a 1s retry. */
    reset(0);
    input_during_on = true;
    on_error = -1;
    expire();
    assert(!blanked && state_work.scheduled && state_work.delay == 0);
    run(&state_work);
    assert(applied_contrast == 128 && state_work.delay == first_deadline);

    /* A very delayed boot handles already-idle time without brightening the panel. */
    reset(0);
    now_ms = OLED_TIMEOUT_MS;
    run(&state_work);
    assert(blanked && on_calls == 1 && contrast_calls == 0);

#if CONFIG_CORNIX_OLED_DIM
    /* At 2min dim once; a key restores normal without resetting animation timing. */
    reset(0);
    run(&state_work);
    now_ms = OLED_DIM_MS - 1;
    run(&state_work);
    assert(contrast_calls == 1 && state_work.delay == 1);
    now_ms++;
    run(&state_work);
    assert(applied_contrast == 32 && last_contrast == 32 && contrast_calls == 2);
    assert(state_work.delay == OLED_TIMEOUT_MS - OLED_DIM_MS);
    assert(display_timer.starts == 0 && !shift_paused);
    oled_activity(NULL);
    run(&state_work);
    assert(applied_contrast == 128 && contrast_calls == 3 && state_work.delay == OLED_DIM_MS);

    /* A contrast error invalidates the cache; input explicitly restores normal. */
    reset(0);
    run(&state_work);
    now_ms = OLED_DIM_MS;
    contrast_error = -1;
    run(&state_work);
    assert(applied_contrast == -1 && state_work.delay == 1000);
    contrast_error = 0;
    oled_activity(NULL);
    run(&state_work);
    assert(applied_contrast == 128 && last_contrast == 128 && contrast_calls == 3);

    /* Repeated dim errors cannot delay the 30min blank deadline. */
    reset(0);
    run(&state_work);
    contrast_error = -1;
    now_ms = OLED_DIM_MS;
    run(&state_work);
    now_ms = OLED_TIMEOUT_MS - 25;
    run(&state_work);
    assert(state_work.delay == 25 && applied_contrast == -1);
    unsigned before_blank = contrast_calls;
    now_ms += 25;
    run(&state_work);
    assert(blanked && on_calls == 1 && contrast_calls == before_blank);
    assert(!state_work.scheduled && shift_paused);

    /* Input arriving inside a dim write triggers prompt brightness recovery. */
    reset(0);
    run(&state_work);
    now_ms = OLED_DIM_MS;
    input_during_contrast = true;
    run(&state_work);
    assert(applied_contrast == 32 && state_work.scheduled && state_work.delay == 0);
    run(&state_work);
    assert(applied_contrast == 128 && state_work.delay == OLED_DIM_MS);

    /* Future scheduling must not overwrite input queued during that scheduling call. */
    reset(0);
    run(&state_work);
    now_ms = OLED_DIM_MS;
    run(&state_work);
    input_during_schedule = true;
    now_ms++;
    run(&state_work);
    assert(applied_contrast == 32 && state_work.delay == 0);
    run(&state_work);
    assert(applied_contrast == 128 && state_work.delay == OLED_DIM_MS);

    /* The same protection applies when an I2C failure is scheduling a retry. */
    reset(0);
    run(&state_work);
    now_ms = OLED_DIM_MS;
    contrast_error = -1;
    input_during_schedule = true;
    run(&state_work);
    assert(applied_contrast == -1 && state_work.delay == 0);
    contrast_error = 0;
    run(&state_work);
    assert(applied_contrast == 128 && state_work.delay == OLED_DIM_MS);

    /* Crossing a deadline during a write immediately selects the new state. */
    reset(0);
    now_ms = OLED_DIM_MS - 5;
    io_advance_ms = 10;
    run(&state_work);
    assert(applied_contrast == 128 && state_work.delay == 0);
    run(&state_work);
    assert(applied_contrast == 32 && state_work.delay == OLED_TIMEOUT_MS - OLED_DIM_MS - 5);

    /* Initialization delayed past the dim threshold does not flash full brightness. */
    reset(0);
    now_ms = OLED_DIM_MS + 1000;
    run(&state_work);
    assert(contrast_calls == 1 && last_contrast == 32 && applied_contrast == 32);
#else
    reset(0);
    run(&state_work);
    now_ms = 120000;
    run(&state_work);
    assert(applied_contrast == 128 && contrast_calls == 1);
    assert(state_work.delay == OLED_TIMEOUT_MS - 120000);
#endif
    puts("OLED C lifecycle checks passed: dim/normal/off, failures, input races, silence, wrap");
    return 0;
}

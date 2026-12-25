/* Host test of observable status transitions; no Zephyr or radio stubs. */
#include <assert.h>
#include <stdio.h>
#include <cornix/half_state.h>

static struct cornix_half_view rows[CORNIX_HALF_COUNT];

static void view(struct cornix_half_model *model) {
    cornix_half_model_view(model, rows);
}

int main(void) {
    struct cornix_half_model model;
    cornix_half_model_init(&model, 100);
    view(&model);
    assert(rows[0].state == CORNIX_HALF_OFFLINE);
    assert(rows[1].state == CORNIX_HALF_OFFLINE);

    /* Reverse arrival / address-slot order: source 0 really is the right half. */
    assert(cornix_half_model_link(&model, 0, true));
    view(&model);
    assert(rows[0].state == CORNIX_HALF_UNIDENTIFIED);
    assert(rows[1].state == CORNIX_HALF_UNIDENTIFIED);
    assert(cornix_half_model_role(&model, 0, model.cookie, CORNIX_HALF_RIGHT));
    view(&model);
    assert(rows[0].state == CORNIX_HALF_OFFLINE);
    assert(rows[1].state == CORNIX_HALF_WAIT_BATTERY);

    /* A measured battery report must match the current connection/session cookie. */
    uint32_t valid_cookie = model.cookie;
    assert(!cornix_half_model_battery_session(&model, 0, valid_cookie + 1, 90));
    assert(cornix_half_model_battery_session(&model, 0, valid_cookie, 0));

    /* Actual BAS zero remains a measured, low battery, never OFF. */
    view(&model);
    assert(rows[1].state == CORNIX_HALF_READY);
    assert(rows[1].battery == 0 && rows[1].low);

    /* Battery may arrive before identity; do not label it by source index. */
    assert(cornix_half_model_link(&model, 1, true));
    assert(cornix_half_model_battery(&model, 1, 76));
    view(&model);
    assert(rows[0].state == CORNIX_HALF_UNIDENTIFIED);
    assert(rows[1].state == CORNIX_HALF_READY && rows[1].battery == 0);
    assert(cornix_half_model_role(&model, 1, model.cookie, CORNIX_HALF_LEFT));
    view(&model);
    assert(rows[0].state == CORNIX_HALF_READY && rows[0].battery == 76);
    assert(!cornix_half_model_needs_role(&model));

    /* Dropped / old-firmware metadata stays unknown without blocking battery or keys. */
    uint32_t old_cookie = model.cookie;
    assert(cornix_half_model_link(&model, 0, false));
    assert(!cornix_half_model_battery(&model, 0, 0));
    assert(!cornix_half_model_battery_session(&model, 0, old_cookie, 50));
    assert(!cornix_half_model_role(&model, 0, old_cookie, CORNIX_HALF_RIGHT));
    view(&model);
    assert(rows[1].state == CORNIX_HALF_OFFLINE && !rows[1].low);
    assert(cornix_half_model_link(&model, 0, true));
    view(&model);
    assert(rows[1].state == CORNIX_HALF_UNIDENTIFIED);
    assert(rows[0].state == CORNIX_HALF_READY && rows[0].battery == 76);
    assert(!cornix_half_model_role(&model, 0, old_cookie, CORNIX_HALF_RIGHT));
    assert(cornix_half_model_role(&model, 0, model.cookie, CORNIX_HALF_RIGHT));
    view(&model);
    assert(rows[1].state == CORNIX_HALF_WAIT_BATTERY); /* no old 0% survives */

    /* Static low indicator has hysteresis, avoiding threshold flicker. */
    assert(cornix_half_model_battery(&model, 0, 16));
    view(&model);
    assert(!rows[1].low);
    assert(cornix_half_model_battery(&model, 0, 15));
    view(&model);
    assert(rows[1].low);
    assert(cornix_half_model_battery(&model, 0, 17));
    view(&model);
    assert(rows[1].low);
    assert(cornix_half_model_battery(&model, 0, 18));
    view(&model);
    assert(!rows[1].low);
    assert(!cornix_half_model_battery(&model, 0, 255));
    assert(!cornix_half_model_battery(&model, 255, 50));
    assert(!cornix_half_model_role(&model, 255, model.cookie, CORNIX_HALF_RIGHT));
    assert(!cornix_half_model_role(&model, 0, model.cookie, 3));

    /* Two connected devices claiming the same side are visibly conflicting. */
    assert(cornix_half_model_role(&model, 1, model.cookie, CORNIX_HALF_RIGHT));
    view(&model);
    assert(rows[1].state == CORNIX_HALF_CONFLICT);
    assert(rows[0].state == CORNIX_HALF_OFFLINE);
    assert(cornix_half_model_role(&model, 1, model.cookie, CORNIX_HALF_LEFT));
    view(&model);
    assert(rows[0].state == CORNIX_HALF_READY && rows[0].battery == 76);
    assert(rows[1].state == CORNIX_HALF_READY && rows[1].battery == 18);

    /* A disconnect must not invalidate the other still-connected peer's battery session. */
    uint32_t shared_cookie = model.cookie;
    assert(cornix_half_model_link(&model, 1, false));
    assert(model.cookie == shared_cookie);
    assert(cornix_half_model_battery_session(&model, 0, shared_cookie, 77));
    assert(!cornix_half_model_battery_session(&model, 1, shared_cookie, 77));
    /* A new connection advances the generation and invalidates old reports from both links. */
    assert(cornix_half_model_link(&model, 1, true));
    assert(model.cookie != shared_cookie);
    assert(!cornix_half_model_battery_session(&model, 0, shared_cookie, 88));
    assert(cornix_half_model_battery_session(&model, 0, model.cookie, 88));

    /* A reused address slot must identify itself again; no saved side assumptions. */
    assert(cornix_half_model_link(&model, 1, false));
    assert(cornix_half_model_link(&model, 0, false));
    view(&model);
    assert(rows[0].state == CORNIX_HALF_OFFLINE);
    assert(rows[1].state == CORNIX_HALF_OFFLINE);
    assert(cornix_half_model_link(&model, 0, true));
    assert(cornix_half_model_role(&model, 0, model.cookie, CORNIX_HALF_LEFT));
    view(&model);
    assert(rows[0].state == CORNIX_HALF_WAIT_BATTERY);
    assert(rows[1].state == CORNIX_HALF_OFFLINE);

    cornix_half_model_init(&model, UINT32_MAX);
    assert(cornix_half_model_link(&model, 0, true));
    assert(model.cookie == 1); /* zero is never a valid session */
    puts("half-state transitions passed");
    return 0;
}

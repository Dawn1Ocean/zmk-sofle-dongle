"""Checked, local hooks for the pinned Cornix BLE central and battery widget."""

from hashlib import sha256
from pathlib import Path
import sys

MARKER = "/* cornix-local: verified half status hooks */"
BATTERY_UPSTREAM_SHA256 = "960ba0de2a6898eda5e4ba88d512e05c2baa6107d5eef9c04f032f4c3a034192"

RELAY_READY_HOOKS = """#if IS_ENABLED(CONFIG_ZMK_SPLIT_RELAY_EVENT)
/* A value handle alone does not mean the peer accepted the CCC subscription. */
static void cornix_relay_report_ready(struct bt_conn *conn) {
    if (!conn) {
        return;
    }
    struct peripheral_slot *slot = peripheral_slot_for_conn(conn);
    uint32_t cookie = slot ? slot->cornix_link_cookie : 0;
    if (!slot || slot->state != PERIPHERAL_SLOT_STATE_CONNECTED ||
        !cookie || slot->cornix_relay_subscribed_cookie != cookie ||
        !slot->relay_event_subscribe_params.value_handle ||
        bt_conn_get_security(conn) < BT_SECURITY_L2) {
        return;
    }
    int source = peripheral_slot_index_for_conn(conn);
    if (source >= 0) {
        cornix_half_status_relay_ready(source, cookie);
    }
}

static void cornix_relay_subscribe_complete(struct bt_conn *conn, uint8_t err,
                                            struct bt_gatt_subscribe_params *params) {
    if (!conn) {
        return;
    }
    struct peripheral_slot *slot = peripheral_slot_for_conn(conn);
    uint32_t cookie = slot ? slot->cornix_link_cookie : 0;
    if (!slot || slot->state != PERIPHERAL_SLOT_STATE_CONNECTED ||
        !cookie || slot->conn != conn || params != &slot->relay_event_subscribe_params) {
        return;
    }
    slot->cornix_relay_subscribed_cookie =
        err == 0 && params->value == BT_GATT_CCC_NOTIFY ? cookie : 0;
    if (slot->cornix_relay_subscribed_cookie) {
        cornix_relay_report_ready(conn);
    }
}
#endif

"""

CHANGES = [
    (
        "#include <zmk/events/position_state_changed.h>",
        "#include <zmk/events/position_state_changed.h>\n"
        + MARKER + "\n#include <cornix/half_status.h>",
    ),
    (
        "    slot->state = PERIPHERAL_SLOT_STATE_OPEN;\n\n"
        "    // Raise events releasing any active positions from this peripheral",
        "    slot->state = PERIPHERAL_SLOT_STATE_OPEN;\n"
        "    slot->cornix_link_cookie = 0;\n"
        "    cornix_half_status_link(index, false);\n\n"
        "    // Raise events releasing any active positions from this peripheral",
    ),
    (
        "    peripherals[idx].state = PERIPHERAL_SLOT_STATE_CONNECTED;\n"
        "    return 0;",
        "    peripherals[idx].state = PERIPHERAL_SLOT_STATE_CONNECTED;\n"
        "    peripherals[idx].cornix_link_cookie = cornix_half_status_link(idx, true);\n"
        "    return 0;",
    ),
    (
        "    struct bt_gatt_subscribe_params relay_event_subscribe_params;\n",
        "    struct bt_gatt_subscribe_params relay_event_subscribe_params;\n"
        "    uint32_t cornix_link_cookie;\n"
        "    uint32_t cornix_relay_subscribed_cookie;\n",
    ),
    (
        "    memset(&slot->relay_event_subscribe_params, 0, sizeof(slot->relay_event_subscribe_params));",
        "    slot->cornix_relay_subscribed_cookie = 0;\n"
        "    memset(&slot->relay_event_subscribe_params, 0, sizeof(slot->relay_event_subscribe_params));",
    ),
    (
        "static void notify_transport_status(void);",
        RELAY_READY_HOOKS + "static void notify_transport_status(void);",
    ),
    (
        "                slot ? slot->relay_event_chunk_reassembly_state.next_sequence : 0);\n"
        "        params->value_handle = 0U;",
        "                slot ? slot->relay_event_chunk_reassembly_state.next_sequence : 0);\n"
        "        if (slot && params == &slot->relay_event_subscribe_params) {\n"
        "            slot->cornix_relay_subscribed_cookie = 0;\n"
        "        }\n"
        "        params->value_handle = 0U;",
    ),
    (
        "            slot->relay_event_subscribe_params.notify = split_central_relay_event_notify_func;\n"
        "            slot->relay_event_subscribe_params.value = BT_GATT_CCC_NOTIFY;",
        "            slot->relay_event_subscribe_params.notify = split_central_relay_event_notify_func;\n"
        "            slot->relay_event_subscribe_params.subscribe = cornix_relay_subscribe_complete;\n"
        "            slot->relay_event_subscribe_params.value = BT_GATT_CCC_NOTIFY;",
    ),
    (
        "static void split_central_security_changed(struct bt_conn *conn, bt_security_t level,\n"
        "                                           enum bt_security_err err) {\n"
        "    struct peripheral_slot *slot = peripheral_slot_for_conn(conn);",
        "static void split_central_security_changed(struct bt_conn *conn, bt_security_t level,\n"
        "                                           enum bt_security_err err) {\n"
        "    struct peripheral_slot *slot = peripheral_slot_for_conn(conn);\n"
        "#if IS_ENABLED(CONFIG_ZMK_SPLIT_RELAY_EVENT)\n"
        "    if (slot && err == 0 && level >= BT_SECURITY_L2) {\n"
        "        cornix_relay_report_ready(conn);\n"
        "    }\n"
        "#endif",
    ),
    (
        '    LOG_DBG("[BATTERY LEVEL NOTIFICATION] data %p length %u", data, length);\n'
        "    uint8_t battery_level = ((uint8_t *)data)[0];",
        '    LOG_DBG("[BATTERY LEVEL NOTIFICATION] data %p length %u", data, length);\n'
        "    uint8_t battery_level = ((uint8_t *)data)[0];\n"
        "    cornix_half_status_battery(peripheral_slot_index_for_conn(conn), battery_level);",
    ),
    (
        "    uint8_t battery_level = ((uint8_t *)data)[0];\n\n"
        '    LOG_DBG("Battery level: %u", battery_level);',
        "    uint8_t battery_level = ((uint8_t *)data)[0];\n"
        "    cornix_half_status_battery(peripheral_slot_index_for_conn(conn), battery_level);\n\n"
        '    LOG_DBG("Battery level: %u", battery_level);',
    ),
]


def patch_central(source):
    if MARKER in source:
        if all(source.count(new) == 1 for old, new in CHANGES):
            return source
        raise ValueError("Cornix half-status marker exists but hooks differ; restore clean ZMK")
    for old, new in CHANGES:
        if source.count(old) != 1:
            raise ValueError("Cornix half-status context changed; review pinned BLE central.c")
        source = source.replace(old, new, 1)
    return source


def patch_battery(source, replacement):
    if source == replacement:
        return source
    if sha256(source.encode()).hexdigest() != BATTERY_UPSTREAM_SHA256:
        raise ValueError("Cornix battery widget differs from its pinned source; review before replacing")
    return replacement


def main():
    if len(sys.argv) != 3:
        sys.exit("Usage: patch_half_status.py PATH_TO_BLE_CENTRAL_C PATH_TO_BATTERY_STATUS_C")
    central = Path(sys.argv[1])
    battery = Path(sys.argv[2])
    replacement = Path(__file__).with_name("cornix_battery_status.c").read_text()
    try:
        old_central = central.read_text()
        old_battery = battery.read_text()
        # Validate both before writing either dependency.
        new_central = patch_central(old_central)
        new_battery = patch_battery(old_battery, replacement)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    if new_central != old_central:
        central.write_text(new_central)
    if new_battery != old_battery:
        battery.write_text(new_battery)
    print("Cornix verified half-status hooks and battery widget verified")
    print("Cornix relay-ready bounded identity recovery hooks verified")


if __name__ == "__main__":
    main()

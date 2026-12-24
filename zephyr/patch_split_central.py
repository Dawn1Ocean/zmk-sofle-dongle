"""Apply a narrow split-central fix to the pinned ZMK source at configure time.

Fail closed on upstream changes; never silently skip or fuzz a patch.
"""
import pathlib
import sys

path = pathlib.Path(sys.argv[1])
source = path.read_text()
marker = "/* cornix-local: retry failed split scans */"

changes = [
    (
        "static int start_scanning(void);",
        """static int start_scanning(void);
/* cornix-local: retry failed split scans */
static void scan_retry_cb(struct k_work *work) { start_scanning(); }
static K_WORK_DELAYABLE_DEFINE(scan_retry_work, scan_retry_cb);""",
    ),
    (
        """    int err = stop_scanning();
    if (err < 0) {
        return false;
    }""",
        """    int err = stop_scanning();
    if (err < 0) {
        release_peripheral_slot(slot_idx);
        k_work_reschedule(&scan_retry_work, K_SECONDS(1));
        return false;
    }""",
    ),
    (
        """    // Start scanning otherwise.
    is_scanning = true;
    int err = bt_le_scan_start(BT_LE_SCAN_PASSIVE, split_central_device_found);
    if (err < 0) {
        LOG_ERR("Scanning failed to start (err %d)", err);
        return err;
    }""",
        """    // Do not start another scan while a connection attempt is pending.
    for (int i = 0; i < ZMK_SPLIT_BLE_PERIPHERAL_COUNT; i++) {
        if (peripherals[i].state == PERIPHERAL_SLOT_STATE_CONNECTING) {
            return 0;
        }
    }

    // A failed start must not leave the software scan flag latched.
    is_scanning = true;
    int err = bt_le_scan_start(BT_LE_SCAN_PASSIVE, split_central_device_found);
    if (err < 0 && err != -EALREADY) {
        is_scanning = false;
        LOG_ERR("Scanning failed to start (err %d)", err);
        k_work_reschedule(&scan_retry_work, K_SECONDS(1));
        return err;
    }""",
    ),
    (
        """    is_enabled = enabled;
    if (enabled) {
        return start_scanning();
    } else {
        int err = stop_scanning();""",
        """    is_enabled = enabled;
    if (enabled) {
        return start_scanning();
    } else {
        k_work_cancel_delayable(&scan_retry_work);
        int err = stop_scanning();""",
    ),
]
if marker in source:
    if all(source.count(new) == 1 for old, new in changes):
        sys.exit(0)
    sys.exit("Cornix BLE patch marker found but contents differ; restore clean dependency.")
for old, new in changes:
    if source.count(old) != 1:
        sys.exit("Cornix BLE patch context changed; review upstream central.c before updating.")
    source = source.replace(old, new, 1)
path.write_text(source)
print("Applied Cornix split-central scan recovery patch")

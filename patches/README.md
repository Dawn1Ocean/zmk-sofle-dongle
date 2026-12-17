# Local ZMK fixes

The pinned Cormoran ZMK dependency remains unmodified in Git. `zephyr/patch_split_central.py` applies the split-central scan recovery at CMake configure time, only for BLE split centrals. It fixes the stale scan flag, retries failed scans after one second, releases a reserved slot when stopping scanning fails, and cancels pending retries when disabled. No bonds are erased and no device is rebooted.

When updating `config/west.yml`, build from a clean west checkout. If the patch context changes, inspect upstream `app/src/split/bluetooth/central.c`; remove the local fix if upstream has equivalent recovery, otherwise adapt and retest. Never bypass the context check. Test out-of-range return, peripheral power cycling, two-hour idle wake, USB suspend/resume, and LED indications on hardware. CI compilation does not prove radio recovery.

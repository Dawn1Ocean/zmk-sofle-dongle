"""Expose the first successful battery sample as valid, including a real 0%."""
from hashlib import sha256
from pathlib import Path
import sys

UPSTREAM_SHA256 = "152753e9646ba980f33f79184f4c7b08b79716ff3b2da3a61f4c9f78d23a1fc4"
MARKER = "/* cornix-local: first battery sample readiness */"
RGB_MARKER = "/* cornix-local: LED-only successful battery sample hook */"

CHANGES = [
    (
        "#include <zmk/workqueue.h>\n",
        "#include <zmk/workqueue.h>\n" + MARKER + "\n"
        "#if IS_ENABLED(CONFIG_CORNIX_HALF_STATUS) && IS_ENABLED(CONFIG_ZMK_SPLIT) && \\\n"
        "    !IS_ENABLED(CONFIG_ZMK_SPLIT_ROLE_CENTRAL)\n"
        "#include <cornix/half_status.h>\n"
        "#endif\n",
    ),
    (
        "static uint8_t last_state_of_charge = 0;\n",
        "static uint8_t last_state_of_charge = 0;\n"
        "static bool battery_state_initialized;\n",
    ),
    (
        "    int rc;\n",
        "    int rc;\n"
        "    bool first_update = !battery_state_initialized;\n",
    ),
    (
        "    if (last_state_of_charge != state_of_charge.val1) {",
        "    if (first_update || last_state_of_charge != state_of_charge.val1) {",
    ),
    (
        "        last_state_of_charge = state_of_charge.val1;\n",
        "        last_state_of_charge = state_of_charge.val1;\n"
        "        battery_state_initialized = true;\n"
        "#if IS_ENABLED(CONFIG_CORNIX_HALF_STATUS) && IS_ENABLED(CONFIG_ZMK_SPLIT) && \\\n"
        "    !IS_ENABLED(CONFIG_ZMK_SPLIT_ROLE_CENTRAL)\n"
        "        if (state_of_charge.val1 >= 0 && state_of_charge.val1 <= 100) {\n"
        "            cornix_half_status_local_battery_sample((uint8_t)state_of_charge.val1);\n"
        "        }\n"
        "#endif\n",
    ),
    (
        "    if (bt_bas_get_battery_level() != last_state_of_charge) {",
        "    if (first_update || bt_bas_get_battery_level() != last_state_of_charge) {",
    ),
]

REQUIRED = (
    MARKER,
    "static bool battery_state_initialized;",
    "bool first_update = !battery_state_initialized;",
    "if (first_update || last_state_of_charge != state_of_charge.val1)",
    "battery_state_initialized = true;",
    "cornix_half_status_local_battery_sample((uint8_t)state_of_charge.val1);",
    "if (first_update || bt_bas_get_battery_level() != last_state_of_charge)",
)

def unpatch_battery(source: str) -> str:
    """Remove only this script's exact patch, for composition with the RGB patch."""
    if MARKER not in source:
        return source
    for old, new in reversed(CHANGES):
        if source.count(new) != 1:
            raise ValueError("Cannot reverse the first-sample patch: context changed")
        source = source.replace(new, old, 1)
    if RGB_MARKER in source:
        if "cornix_rgbled_battery_sample" not in source:
            raise ValueError("Reversing the first-sample patch did not restore the validated RGB hook")
        return source
    if sha256(source.encode()).hexdigest() != UPSTREAM_SHA256:
        raise ValueError("Reversing the first-sample patch did not restore pinned battery.c")
    return source

def patch_battery(source: str) -> str:
    if MARKER in source:
        if all(token in source for token in REQUIRED):
            return source
        raise ValueError("Battery initial-sample marker exists but its hook is incomplete")
    rgb_patched = RGB_MARKER in source
    if rgb_patched:
        if "cornix_rgbled_battery_sample" not in source:
            raise ValueError("RGB battery marker exists without its validated sample hook")
    elif sha256(source.encode()).hexdigest() != UPSTREAM_SHA256:
        raise ValueError("ZMK battery.c differs from its pinned source; review before patching")
    for old, new in CHANGES:
        if source.count(old) != 1:
            raise ValueError("Battery initial-sample context changed; review pinned battery.c")
        source = source.replace(old, new, 1)
    if not all(token in source for token in REQUIRED):
        raise ValueError("Battery initial-sample patch differs from the reviewed result")
    return source

def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: patch_battery_initial_sample.py PATH_TO_BATTERY_C")
    path = Path(sys.argv[1])
    try:
        original = path.read_text()
        patched = patch_battery(original)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    if patched != original:
        path.write_text(patched)
    print("First successful battery sample and half-status relay hook verified")

if __name__ == "__main__":
    main()

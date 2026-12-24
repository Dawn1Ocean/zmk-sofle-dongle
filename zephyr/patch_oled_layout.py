"""Fit the pinned status screen inside a one-pixel OLED shifting margin.

Read and write exact bytes: a newline conversion or any upstream/patch edit is
an intentional review gate, rather than a silently accepted source variant.
"""

from hashlib import sha256
from pathlib import Path
import sys

UPSTREAM_SHA256 = "15cc30ef0d361e25dbaed3f3693c13386835b570e29bd233d28c806de4d085d7"
PATCHED_SHA256 = "b8f5c6d4d6c2ebd1793d203aa83eb01bb6574dd7e758653969bc033dcdd89824"
MARKER = b"/* cornix-local: one-pixel OLED content margin */"

CHANGES = [
    (
        b'#include "custom_status_screen.h"',
        b'#include "custom_status_screen.h"\n'
        b"#include <cornix/oled_shift.h>",
    ),
    (
        b"    lv_obj_add_style(screen, &global_style, LV_PART_MAIN);",
        b"    lv_obj_add_style(screen, &global_style, LV_PART_MAIN);\n\n"
        b"    " + MARKER + b"\n"
        b"    lv_obj_t *content = screen;\n"
        b"#if IS_ENABLED(CONFIG_CORNIX_OLED_SHIFT)\n"
        b"    content = cornix_oled_shift_create(screen);\n"
        b"#endif",
    ),
    *[
        (
            b"(&" + name + b", screen);",
            b"(&" + name + b", content);",
        )
        for name in (
            b"output_status_widget",
            b"wpm_status_widget",
            b"bongo_cat_widget",
            b"modifiers_widget",
            b"hid_indicators_widget",
            b"layer_status_widget",
            b"dongle_battery_status_widget",
        )
    ],
    (
        b"    lv_obj_align(zmk_widget_bongo_cat_obj(&bongo_cat_widget), "
        b"LV_ALIGN_BOTTOM_RIGHT, 0, -7);",
        b"#if IS_ENABLED(CONFIG_CORNIX_OLED_SHIFT)\n"
        b"    /* Every pinned cat frame is 50x26; fix its box before align_to. */\n"
        b"    lv_obj_set_size(zmk_widget_bongo_cat_obj(&bongo_cat_widget), 50, 26);\n"
        b"    /* Three battery rows end just above the cat in the 62px content. */\n"
        b"    lv_obj_align(zmk_widget_bongo_cat_obj(&bongo_cat_widget), "
        b"LV_ALIGN_BOTTOM_RIGHT, 0, -6);\n"
        b"#else\n"
        b"    lv_obj_align(zmk_widget_bongo_cat_obj(&bongo_cat_widget), "
        b"LV_ALIGN_BOTTOM_RIGHT, 0, -7);\n"
        b"#endif",
    ),
    (
        b"    return screen;",
        b"#if IS_ENABLED(CONFIG_CORNIX_OLED_SHIFT)\n"
        b"    lv_obj_update_layout(content);\n"
        b"#endif\n"
        b"    return screen;",
    ),
]


def patch_layout(source: bytes) -> bytes:
    digest = sha256(source).hexdigest()
    if digest == PATCHED_SHA256:
        return source
    if digest != UPSTREAM_SHA256:
        raise ValueError("Cornix OLED layout differs from its pinned original/patch; review display module")
    for old, new in CHANGES:
        if source.count(old) != 1:
            raise ValueError("Cornix OLED layout patch context changed; review pinned status screen")
        source = source.replace(old, new, 1)
    if sha256(source).hexdigest() != PATCHED_SHA256:
        raise ValueError("Cornix OLED layout patch differs from the reviewed result")
    return source


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: patch_oled_layout.py PATH_TO_CUSTOM_STATUS_SCREEN_C")
    path = Path(sys.argv[1])
    try:
        original = path.read_bytes()
        patched = patch_layout(original)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    if patched != original:
        path.write_bytes(patched)
    print("Cornix OLED pixel-shift layout hooks verified")


if __name__ == "__main__":
    main()

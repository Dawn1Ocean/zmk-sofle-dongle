"""Pause the pinned ZMK display tick without exporting its private timer."""

from hashlib import sha256
from pathlib import Path
import sys

MARKER = "/* cornix-local: pause display ticks while blanked */"
UPSTREAM_SHA256 = "eea49cd80429d6140df3ffa23cfe0dca4d556192e04509aaec9c3ecd0c9a6bef"
PATCHED_SHA256 = "e33e8f68cb5bd1d03261f4e29bfaf346da59cc49ecd9ee4de8c7664398328c56"

CHANGES = [
    (
        "#include <zmk/display/status_screen.h>",
        "#include <zmk/display/status_screen.h>\n"
        + MARKER + "\n#include <cornix/display_idle.h>",
    ),
    (
        "void display_tick_cb(struct k_work *work) { lv_task_handler(); }",
        "/* Accessed only on the display work queue, including queued ticks. */\n"
        "static bool cornix_display_updates_paused;\n\n"
        "void display_tick_cb(struct k_work *work) {\n"
        "    if (!cornix_display_updates_paused) {\n"
        "        lv_task_handler();\n"
        "    }\n"
        "}",
    ),
    (
        "K_TIMER_DEFINE(display_timer, display_timer_cb, NULL);\n\n"
        "void unblank_display_cb(struct k_work *work) {",
        "K_TIMER_DEFINE(display_timer, display_timer_cb, NULL);\n\n"
        "void cornix_display_pause_updates(void) {\n"
        "    cornix_display_updates_paused = true;\n"
        "#if !IS_ENABLED(CONFIG_ARCH_POSIX)\n"
        "    k_timer_stop(&display_timer);\n"
        "#endif\n"
        "}\n\n"
        "void cornix_display_resume_updates(void) {\n"
        "    if (!cornix_display_updates_paused) {\n"
        "        return;\n"
        "    }\n"
        "    cornix_display_updates_paused = false;\n"
        "#if !IS_ENABLED(CONFIG_ARCH_POSIX)\n"
        "    k_timer_start(&display_timer, K_MSEC(CONFIG_ZMK_DISPLAY_TICK_PERIOD_MS),\n"
        "                  K_MSEC(CONFIG_ZMK_DISPLAY_TICK_PERIOD_MS));\n"
        "#endif\n"
        "}\n\n"
        "void unblank_display_cb(struct k_work *work) {",
    ),
]


def patch_display(source):
    digest = sha256(source.encode()).hexdigest()
    if digest == PATCHED_SHA256:
        return source
    if digest != UPSTREAM_SHA256:
        raise ValueError("Cornix display-pause source differs from its pinned original/patch; review ZMK")
    for old, new in CHANGES:
        if source.count(old) != 1:
            raise ValueError("Cornix display-pause context changed; review pinned display/main.c")
        source = source.replace(old, new, 1)
    if sha256(source.encode()).hexdigest() != PATCHED_SHA256:
        raise ValueError("Cornix display-pause patch differs from the reviewed result")
    return source


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: patch_display_pause.py PATH_TO_DISPLAY_MAIN_C")
    path = Path(sys.argv[1])
    try:
        original = path.read_text()
        patched = patch_display(original)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
    if patched != original:
        path.write_text(patched)
    print("Cornix OLED display-tick pause hooks verified")


if __name__ == "__main__":
    main()

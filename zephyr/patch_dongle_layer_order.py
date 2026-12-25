"""Fix layer-name lookup in the pinned dongle display module."""

from pathlib import Path
import sys


if len(sys.argv) != 2:
    sys.exit("Usage: patch_dongle_layer_order.py PATH_TO_LAYER_STATUS_C")

path = Path(sys.argv[1])
source = path.read_text()
old = ".label = zmk_keymap_layer_name(index)"
new = ".label = zmk_keymap_layer_name(zmk_keymap_layer_index_to_id(index))"

if source.count(new) == 1 and old not in source:
    print("OLED layer ID lookup already verified")
elif source.count(old) == 1 and new not in source:
    path.write_text(source.replace(old, new, 1))
    print("OLED layer ID lookup patched and verified")
else:
    sys.exit(f"Unexpected OLED layer-name lookup context in {path}; review the pinned module")

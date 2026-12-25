# Sofle upstream maintenance
Use main for this Sofle only. Keep the Cornix maintenance branch independent.
Create future sofle/upgrade branches from main and target main via PR. The workflow
checks the GitHub merge commit, all seven local patches over nine exact upstream
files, host regressions, four firmware targets and UF2 validation.
Review source revisions, run scripts/check_upstream.py --candidate PROJECT=SHA
before changing a pin, and review all candidate changes even when the patches
still apply. Then update west.yml, the fixture lock and affected patch guards/tests
together. The check cannot prove an unindexed API or a physical device is compatible.
See scripts/patch-manifest.json for patch purpose and removal conditions.
The original Sofle nice!nano v2 application range is [0x26000, 0xEC000);
retain settings and bootloader partitions. Do not use the Cornix nosd option.
The validator expects three normal files and one reset image; do not distribute
the reset image as a normal upgrade. For physical acceptance back up the current
Studio keymap, verify settings/bonds and all three devices, keymap/encoder,
both nice!view displays, OLED dim/shift/blank/wake, native RGB/backlight behavior,
DYA features, pairing, idle wake and reconnection. Do not assume firmware byte
checks prove physical compatibility. Keep the old main firmware for rollback.
The hardware/keymap baseline test is an explicit migration guard; if the user
later intentionally changes bindings or hardware, review and update its baseline.
Direct dependencies and the reusable build/draw workflow use reviewed commit
pins. The ZMK west imports remain governed by the pinned upstream manifest;
transitive movable refs and container tags require separate reproducibility review.

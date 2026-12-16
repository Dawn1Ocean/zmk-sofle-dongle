# Cornix firmware maintenance

- Keep the ZMK and LED module revisions pinned in config/west.yml.
- The split-central recovery patch is in zephyr/patch_split_central.py; the module CMake applies it to the fetched ZMK source during configuration, not to the upstream repository. It matches exact contexts and fails the build if they change.
- Before upgrading ZMK, inspect upstream split/bluetooth/central.c for equivalent fixes; remove the local patch if superseded, otherwise adapt and test it.
- Test both halves going out of range and returning, power cycling each half, and waking after the two-hour sleep timeout; test USB suspend/resume independently.
- Cornix LED support uses the upstream cornix_indicator shield and pinned hitsmaxft/zmk-rgbled-widget. Test connection, disconnect, battery indications and idle power before changing that revision.
- Normal UF2 upgrades do not intentionally erase settings. Avoid settings-reset firmware unless needed; back up DYA keymap first. Runtime settings can override compiled defaults.

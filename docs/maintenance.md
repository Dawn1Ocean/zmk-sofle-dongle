# Cornix firmware maintenance

- Keep the ZMK and LED module revisions pinned in config/west.yml.
- The split-central recovery patch is in zephyr/patch_split_central.py; the module CMake applies it to the fetched ZMK source during configuration, not to the upstream repository. It matches exact contexts and fails the build if they change.
- Before upgrading ZMK, inspect upstream split/bluetooth/central.c for equivalent fixes; remove the local patch if superseded, otherwise adapt and test it.
- Test both halves going out of range and returning, power cycling each half, and waking after the two-hour sleep timeout; test USB suspend/resume independently.
- Cornix LED support uses the upstream cornix_indicator shield and pinned hitsmaxft/zmk-rgbled-widget. Test connection, disconnect, battery indications and idle power before changing that revision.
- Normal UF2 upgrades do not intentionally erase settings. Avoid settings-reset firmware unless needed; back up DYA keymap first. Runtime settings can override compiled defaults.

## System + Nav conditional layer

- `config/cornix.keymap` activates the new Extra layer (stable ID 3) while both original non-base layers (stable IDs 1 and 2) are active. These IDs do not change when Studio renames or reorders the layers.
- Extra is appended after the three existing layers and starts with 50 transparent key bindings and transparent encoder bindings. Its key assignments remain editable in DYA Studio. Transparent bindings fall through to the still-active parent layers.
- With the existing three layers present, upgrading from the three-layer firmware preserves saved names, bindings, and ordering: the saved three-byte order replaces only the first three entries of the new four-entry default order. Keep Extra at a higher priority than both parent layers in DYA.
- The two physical Momentary positions are 42 (left) and 45 (right). Both must remain usable in the opposite parent layer. The compiled Nav default at position 45 is now transparent instead of Home; saved DYA overrides still take precedence.
- Validate both press orders: left then right, and right then left. Both held should show Extra. Releasing either key should return to the remaining parent layer, and releasing both should return to Base. If only one press order fails, set the other Momentary position in that first-active parent layer to Transparent in DYA and save.
- Update only the dongle for this change. No settings reset or peripheral reflash is required.

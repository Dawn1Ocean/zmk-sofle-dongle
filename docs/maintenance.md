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
- The current Base defaults place System (`&mo 2`) at position 43 (left inner thumb) and Nav (`&mo 1`) at position 44 (right inner thumb), matching the user's saved screenshot. Indices are zero-based and follow the Cornix physical layout. Both must remain usable in the opposite parent layer. Saved DYA overrides still take precedence.
- Validate both press orders: left then right, and right then left. Both held should show Extra. Releasing either key should return to the remaining parent layer, and releasing both should return to Base. If only one press order fails, set the other Momentary position in that first-active parent layer to Transparent in DYA and save.
- Update only the dongle for this change. No settings reset or peripheral reflash is required.

## DYA runtime macros and Combos

- The dongle enables `zmk-feature-runtime-macro`, `zmk-feature-runtime-combo`, and their shared `zmk-feature-custom-settings` store. All three revisions are pinned in `config/west.yml`; their RPC schemas match DYA Studio `v2026.09.20.0`.
- There are eight macro slots and eight Combo slots. Macros have a 256-byte encoded-body limit, a 4096-byte shared name/body pool, and a 64-action playback limit. The core behavior queue holds 128 events so a sequence of 64 taps can enqueue both press and release events.
- `runtime_macro.dtsi` declares the Runtime Macro behavior without assigning keys or creating example macros. The driver and custom settings modules are enabled only on the dongle. Keep this include unconditional: Zephyr processes devicetree before Kconfig. The four layers and every existing key/encoder binding are retained; all user choices remain in DYA Studio.
- Preserve `ZMK_BEHAVIOR_LOCAL_ID_TYPE_SETTINGS_TABLE`. Do not copy the macro README's CRC16 example into this existing installation: old IDs are restored by behavior name, and newly added behaviors receive new saved IDs.
- Custom RPC requests can carry up to 192 payload bytes, and the RX ring buffer is 256 bytes. The pinned core decodes frames incrementally; these are separate buffer limits, not a claim that a complete escaped frame fits in the RX ring. The main stack is 2048 bytes because persisted custom settings load on that thread; the existing RPC stack and low-priority work queue remain separate.
- Sticky Key and Caps Word were already compiled into the firmware. Users can bind them in DYA without additional firmware changes.

## Identified left/right OLED status

- Enable `CORNIX_HALF_STATUS` on the normal dongle and both normal peripheral targets. It defaults off and is not enabled for either settings-reset image. This update requires flashing all three normal images; no settings reset or re-pairing is intentionally required.
- The left and right builds report their explicit board roles over the existing split relay. Bluetooth address-slot indices are never treated as left/right labels. A versioned request/reply and session cookie prevent old queued replies from identifying a new connection.
- Identity queries run only after connection changes, on the existing low-priority work queue. At most six attempts are made, after approximately 1, 3, 7, 15, 31, and 63 seconds, stopping when all connected halves are identified. There is no identity heartbeat, extra ADC polling, or key-processing wait. The peripheral low-priority stack is 1536 bytes to cover the reply and existing relay serialization.
- The checked hooks in `zephyr/patch_half_status.py` read real BAS notifications and initial reads separately from the upstream synthetic disconnect value of zero. The existing battery reporting cadence is unchanged. Disconnect clears the cached measurement; reconnect requires fresh identity and battery data.
- The OLED keeps its three-row battery area, labeled `D`, `L`, and `R`. An identified connected half shows its percentage, including a real `0%`; `--%` means its battery has not yet been read; `OFF` means that side is absent and no unidentified connected peer could be it; `?` means identity is still unknown; `ERR` means two connected devices claim the same side.
- At 15% or below, a half's row adds `!` and static inverse text. The warning clears at 18% or above to avoid repeated threshold changes. Status updates neither restart the 30-minute OLED inactivity timer nor wake a blanked screen. The existing output, modifiers, lock indicators, cat animation, and stable-ID layer-name patch remain in place.
- The battery widget replacement is stored locally in `zephyr/cornix_battery_status.c`; replacement requires the exact pinned upstream widget hash. The BLE hooks require exact contexts and are idempotent. Review these hooks and the separate scan-recovery patch together before changing the core or display revision.

Run the pure state-transition checks with a host C compiler:

```sh
cc -std=c11 -Wall -Wextra -Werror -Izephyr/include zephyr/cornix_half_state.c tests/cornix_half_state.c -o /tmp/cornix-half-state-test
/tmp/cornix-half-state-test
```

These checks cover reversed connection order, unknown identity, measured zero, disconnect/reconnect, stale replies, role conflicts, slot reuse, invalid data, and warning thresholds. They do not measure physical radio latency or battery life.

## Idle power fixes

- The normal Cornix peripheral targets apply `zephyr/patch_rgbled_spi_pm.py` to the pinned RGB widget. SPI3 is used only by the two WS2812 indicators. Its PM suspend/resume operations are serialized with strip writes by the existing widget mutex. When the LED power rail is switched off, suspend the SPI controller as well; resume it before the next frame. Preserve the indicator colors, debounce, BLE parameters, sleep settings, and saved keymap.
- This calls the existing Zephyr/nrfx suspend and uninitialization path, including the nRF52840 anomaly 195 workaround and sleep pinctrl. Merely disabling SPIM3 after a transfer does not execute that workaround in the pinned HAL. Do not replace this with an application-level register write or globally enable runtime PM for unrelated devices.
- The SPI change applies only to normal left/right Cornix builds with the WS2812 widget. The dongle and settings-reset targets do not receive it. Handle failed power or PM transitions without recording a false success or issuing a frame through a controller that could not resume.
- The dongle applies `zephyr/patch_display_pause.py` to the pinned display core. `zephyr/oled_idle.c` uses the resulting API on the display work queue: after successful 30-minute blanking, stop the display tick and ignore a tick already queued before the stop. After successful unblanking, restore the normal tick. LVGL animation handling runs from this tick; this configuration has no separate LVGL flush thread.
- Only actual key/encoder activity renews the OLED deadline. Battery, connection, and identity updates still update cached widget state without waking the screen. Check the latest activity timestamp before blanking so a queued timeout cannot override recent input. Failed display transitions remain retryable.
- Both patches require the reviewed upstream source and verify already-patched content. If the core or RGB revision changes, re-review the power transitions rather than weakening these checks. Keep these changes separate from future LED battery-display cleanup or battery-percentage smoothing.
- Validation must cover normal power-off/wake, already-active/suspended devices, failed PM and display operations, and queued display ticks. Build all three normal images, confirm the configuration and flash partitions remain unchanged, and verify UF2 addresses before delivery. These checks do not establish a measured current reduction or a battery-life increase on physical hardware.

## Base defaults synchronized with the saved layout

- Match the user-supplied Base screenshot and the subsequent parameter clarification. On the left, the inner standalone key is consumer Mute (`C_MUTE`, HID usage `0x0C00E2`), despite its Alt-like icon; the lower outer keys are Left Ctrl / Caps Lock / Left Alt; the thumb keys are Left GUI / Space / System.
- The right side keeps the layout shown in that same screenshot: inner standalone Up, outer Right Shift, thumb keys Nav / Enter / Delete, and lower Left / Down / Right arrows. This synchronizes the repository defaults with the user's current layout rather than migrating or overwriting saved runtime bindings.
- Only Base bindings change. The other three layer binding arrays, layer IDs/names, conditional-layer rule and encoder bindings remain unchanged. At positions 43 and 44, the opposite parent layers remain transparent, allowing either press order to enter Extra.
- The user's existing Studio keymap continues to override compiled defaults. Do not erase settings to apply this update; the screenshot already shows the desired layout saved on the device.

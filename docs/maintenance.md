# Cornix firmware maintenance

## Branch and maintenance scope

`main` is the repository's default branch and contains firmware for another keyboard.
Leave its contents, branch name and default-branch setting unchanged. Cornix pull
requests must target `cornix-v3.0.0-dongle` explicitly; do not accept GitHub's default
PR base without checking it.

The current maintenance candidate, `cornix/maintenance/upstream-checks`, starts from
Build 61 (`df85efd57ff341a0b7f82e89ccb05e6e38a0677e`) and targets the Cornix maintenance
branch. Future dependency upgrades use `cornix/upgrade/<name>` branches created from
`cornix-v3.0.0-dongle`. See [Upstream upgrade procedure](upstream-upgrades.md) for the
preflight commands, review boundaries and hardware acceptance checklist, and the
[patch index](../patches/README.md) for all local dependency patches.

This maintenance change adds CI checks, patch inventory and upgrade documentation.
It does not change the runtime firmware, keymap, OLED behavior or dependency
revisions. There is no need to flash another image just to adopt these checks.
The firmware instructions below continue to describe the existing Build 61 behavior.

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
- The initial identity round runs after connection changes on the existing low-priority work queue. At most six attempts are made, after approximately 1, 3, 7, 15, 31, and 63 seconds, stopping when all connected halves are identified. If that round has already exhausted its attempts when a still-unknown peer's relay subscription becomes ready, that peer can trigger one additional bounded round. A successful CCC subscription and encrypted current connection are required; a discovered value handle alone is insufficient. Early or repeated ready notifications do not reset an active round. Pending recovery work is checked against the connection cookie, and disconnect clears that peer's ready state.
- There is no identity heartbeat, extra ADC polling, or key-processing wait. Each peer contributes at most one ready-triggered recovery opportunity per connection; old firmware that cannot answer identity queries still reaches a finite stop. The peripheral low-priority stack remains 1536 bytes to cover the reply and existing relay serialization.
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

## Automated regression and firmware checks

- [The Cornix workflow](../.github/workflows/build.yml) runs in this order: branch scope and upstream patch preflight, host regression tests, the existing five-target build, then UF2 artifact validation. A failure blocks the later stages. Reports are uploaded separately from the `firmware` artifact.
- Push builds are limited to `cornix-v3.0.0-dongle` and the existing `fix/cornix-zephyr-4-1-peripheral-build` branch. Candidate branches run through pull requests targeting `cornix-v3.0.0-dongle`; they do not also trigger a push build. Pull request checks use GitHub's default `refs/pull/<number>/merge` checkout, testing the proposed Cornix merge rather than only the source-branch tip. Manual dispatch accepts those two named branches or a `cornix/` branch and rejects `main`.
- The reusable ZMK workflow and the directly invoked checkout, Python and artifact actions are pinned to reviewed commit SHAs. The CI changes retain the pinned dependencies in `config/west.yml` and the board build matrix. The reusable workflow still owns its build container; review the resulting SDK/container identity when maintaining build dependencies.
- [The upstream checker](../scripts/check_upstream.py) inventories all seven patch scripts and their ten source files across four projects. It validates the current lock and CMake application order, applies the patches twice in a temporary west-shaped workspace, and checks the second pass changes no file. It does not edit the actual source checkout, `west.yml`, fixture lock or patch hashes. Its optional candidate mode reports revision/file changes and requires review even when all patches still apply; it does not certify a whole upstream release.
- `scripts/run_regression.py` verifies `scripts/regression-fixtures.json` against the fixed repositories and commits in `config/west.yml`. It fetches ten reviewed upstream files through the GitHub Contents API, verifies their reported metadata and Git blob identity, and writes the decoded bytes without newline normalization. These cover all indexed patch targets, including the layer widget, battery widget and three RPC files as well as the earlier five sources. A source mismatch fails before tests execute.
- The runner compiles/runs the pure half-state model, then runs each `tests/test_*.py` once. OLED, RGB and identity suites receive their explicitly declared upstream fixtures. The legacy patch and upstream-checker suites receive an explicit `--fixture-dir DIR`. Missing required suites fail instead of being silently skipped. Optional `--fixture-dir DIR` on the runner requires an identical `fixtures.json` and verifies every file's bytes, enabling the same checks offline.
- `scripts/validate_uf2.py` requires the exact three normal and two reset filenames from the current matrix. It checks each UF2's framing, payloads, sequence, non-overlapping addresses and nRF52840 family. Normal images must start at `0x1000` and stay below `0xD4000`. This checks image format and addresses; it does not infer runtime reset behavior from file bytes. Final configuration review still verifies normal images do not enable settings reset.
- Test and artifact reports record pass/fail status. Normal firmware delivery packages include only the three normal UF2 files; reset images remain separate. The CI checks themselves add no device-side periodic work, display page or key assignment.

Run the fixed-dependency preflight and all host checks from the repository root:

```sh
python3 -m pip install -r scripts/requirements-ci.txt
python3 scripts/check_upstream.py --report upstream_report.json --markdown upstream_report.md
python3 scripts/run_regression.py --report regression_report.json
```

For an offline run, pass the same verified ten-file directory with
`--fixture-dir /path/to/fixtures` to both commands. Candidate preflight uses
`--candidate PROJECT=SHA` and has intentionally stricter adoption rules; see the
[upgrade procedure](upstream-upgrades.md#check-a-proposed-upstream-commit).

Validate an extracted Actions firmware artifact with:

```sh
python3 scripts/validate_uf2.py /path/to/extracted-firmware --report uf2_validation_report.json
```

## Idle power fixes

- The normal Cornix peripheral targets apply `zephyr/patch_rgbled_spi_pm.py` to the pinned RGB widget. SPI3 is used only by the two WS2812 indicators. Its PM suspend/resume operations are serialized with strip writes by the existing widget mutex. When the LED power rail is switched off, suspend the SPI controller as well; resume it before the next frame. Preserve the indicator colors, debounce, BLE parameters, sleep settings, and saved keymap.
- This calls the existing Zephyr/nrfx suspend and uninitialization path, including the nRF52840 anomaly 195 workaround and sleep pinctrl. Merely disabling SPIM3 after a transfer does not execute that workaround in the pinned HAL. Do not replace this with an application-level register write or globally enable runtime PM for unrelated devices.
- The SPI change applies only to normal left/right Cornix builds with the WS2812 widget. The dongle and settings-reset targets do not receive it. Handle failed power or PM transitions without recording a false success or issuing a frame through a controller that could not resume.
- The dongle applies `zephyr/patch_display_pause.py` to the pinned display core. `zephyr/oled_idle.c` uses the resulting API on the display work queue: after successful 30-minute blanking, stop the display tick and ignore a tick already queued before the stop. After successful unblanking, restore the normal tick. LVGL animation handling runs from this tick; this configuration has no separate LVGL flush thread.
- Only actual key/encoder activity renews the OLED deadline. Battery, connection, and identity updates still update cached widget state without waking the screen. Check the latest activity timestamp before blanking so a queued timeout cannot override recent input. Failed display transitions remain retryable.
- Both patches require the reviewed upstream source and verify already-patched content. If the core or RGB revision changes, re-review the power transitions rather than weakening these checks. OLED percentage reporting remains separate from the LED's private display filtering.
- Validation must cover normal power-off/wake, already-active/suspended devices, failed PM and display operations, and queued display ticks. Build all three normal images, confirm the configuration and flash partitions remain unchanged, and verify UF2 addresses before delivery. These checks do not establish a measured current reduction or a battery-life increase on physical hardware.

## OLED pixel shift and idle dimming

- The normal dongle adds one-pixel OLED shifting and idle dimming to its existing display work queue. The default shift interval is 120 seconds; horizontal and vertical offsets remain within one pixel of the centered position. No independent Zephyr polling thread, radio traffic, battery sample or key-processing delay is added for the shift.
- The checked layout patch applies only to the pinned display module's `custom_status_screen.c`. It creates a 126-by-62 content area within the 128-by-64 screen, preserving the font and widget sizes. Edge margins and the cat/layer anchors are adjusted to leave room for every shift position. Keep the existing battery rows, output state, modifiers, lock indicators, layer name and cat; no information page or key assignment is added.
- After two minutes without a real key or encoder event, the display contrast changes from the normal value 128 to the dim value 32. These are controller settings, not measured brightness or power percentages. Thirty minutes without input still blanks the screen and stops the existing display tick. Battery, connection and identity updates do not renew either inactivity deadline or wake a blanked display.
- Actual input restores the normal contrast and renews the inactivity deadlines. Display operations remain on the dedicated display work queue. Record a changed dim/blank state only after its hardware operation succeeds; failed transitions remain retryable without requiring another key press.
- A failed panel command leaves the hardware state unknown, since a bus error does not prove the command had no effect. Reconfirm the required on/off state on recovery; a failed contrast write likewise invalidates the cached contrast. Before extending a delayed deadline, recheck the same input timestamp used to calculate it so that concurrent input cannot lose its immediate wake or brightness restore.
- The shift uses an LVGL timer. Successful blanking pauses it along with the display tick. A successful wake resets its interval before resuming, preventing missed shifts from being replayed after a long sleep. Ordinary typing must not repeatedly reset the shift timer.
- Verify all shift positions with three `100%` battery values, low-battery markers, `OFF`/`ERR`, cat animation frames and long scrolling layer names. Test dimming, fresh input around expired deadlines, failed contrast/blank/wake operations, uptime wrap and a long blanked interval. Host checks and builds cannot establish physical OLED lifetime, exact brightness or measured current savings.
- The OLED changes affect only the dongle. The earlier half-identity and LED battery fixes remain part of the combined normal firmware package. Preserve the existing settings partitions, saved DYA keymap and Bluetooth pairing during normal upgrades.

The normal dongle enables `CONFIG_CORNIX_OLED_SHIFT` and `CONFIG_CORNIX_OLED_DIM`.
The display defaults are centralized in `zephyr/Kconfig`:

| Setting | Default | Meaning |
| --- | ---: | --- |
| `CONFIG_CORNIX_OLED_SHIFT_INTERVAL_SECONDS` | 120 | Time between one-pixel shift steps while the display is active |
| `CONFIG_CORNIX_OLED_DIM_AFTER_SECONDS` | 120 | Input inactivity before dimming |
| `CONFIG_CORNIX_OLED_DIM_CONTRAST` | 32 | Dimmed controller contrast |
| `CONFIG_CORNIX_OLED_NORMAL_CONTRAST` | 128 | Normal controller contrast |
| `CONFIG_CORNIX_OLED_BLANK_AFTER_SECONDS` | 1800 | Input inactivity before complete blanking |

These are firmware build settings. Changing them does not add a DYA settings page.

## LED battery validity and private filtering

- A normal Cornix peripheral records a successful, in-range battery sample in the LED widget's private atomic cache. The cache starts as unknown; zero is a valid percentage. The checked hook runs after the existing sensor fetch and channel read, including the first successful zero sample for which the core emits no percentage-change event.
- The hook performs no LED writes, scheduling, ADC requests, settings writes or Bluetooth traffic. Core battery state, BAS updates, battery-history events and the existing sampling/idle timers retain their original behavior. Idle or sleeping LEDs are not awakened by this cache update.
- The LED's existing display paths use the valid cached percentage, including zero. Startup retry and unknown indication apply only while no valid sample exists. The low-battery notification filter keeps its EMA in private data and never changes the shared battery event; a real zero is not hidden by an older smoothed percentage.
- The same checked patch script validates the pinned RGB widget and core battery source before writing either. Keep its CMake invocation supplied with both paths and review both files together when updating the pinned core or RGB module.

## Base defaults synchronized with the saved layout

- Match the user-supplied Base screenshot and the subsequent parameter clarification. On the left, the inner standalone key is consumer Mute (`C_MUTE`, HID usage `0x0C00E2`), despite its Alt-like icon; the lower outer keys are Left Ctrl / Caps Lock / Left Alt; the thumb keys are Left GUI / Space / System.
- The right side keeps the layout shown in that same screenshot: inner standalone Up, outer Right Shift, thumb keys Nav / Enter / Delete, and lower Left / Down / Right arrows. This synchronizes the repository defaults with the user's current layout rather than migrating or overwriting saved runtime bindings.
- Only Base bindings change. The other three layer binding arrays, layer IDs/names, conditional-layer rule and encoder bindings remain unchanged. At positions 43 and 44, the opposite parent layers remain transparent, allowing either press order to enter Extra.
- The user's existing Studio keymap continues to override compiled defaults. Do not erase settings to apply this update; the screenshot already shows the desired layout saved on the device.

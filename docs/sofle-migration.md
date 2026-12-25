# Sofle migration candidate (not a release)

Base: main 74e33dc118f22fa9a450a08d2b99982a8677ff94; runtime implementation reuses reviewed common components from Cornix 45365f6a0b4d647a7ba972d58d7312424a297946. The internal cornix_ names in shared modules are retained to minimize logic changes and reuse existing tests. Only Sofle shields enable the module.

- Preserve all compiled key bindings, 4 layers, conditional layer rule, physical layout, matrix wiring, encoder, native RGB and both nice!view shields. New DYA runtime behaviors are registered without assigning keys.
- Switch to the tested Cormoran Zephyr 4.1 core and pinned DYA/modern display modules. The old optional Mario custom shield and Prospector adapter are not part of the existing active matrix; omit those unused legacy dependencies. No nosd snippet: the original nice!nano v2 SoftDevice application and storage boundaries must remain 0x26000–0xEC000 and 0xEC000–0xF4000.
- Keep two-hour sleep on halves, original BLE TX, debounce and board wiring. Disable dongle deep sleep. Preserve display layout content, add 120 s dim and shift, 1800 s blank, with existing 129-column overlay and 128 visible pixels.
- Explicit left/right role is selected by Sofle shield, not the connection order. Reuse bounded connection-time handshake, measured BAS state and D/L/R widget. Normal firmware uses relay, BLE management, settings and battery history; only central hosts Studio and runtime macro/combo/stream RPC.
- Use native RGB rather than Cornix RGB module. Keep user RGB defaults/commands, enable existing backlight auto-idle, serialize native frame/PM actions and suspend dedicated SPI3 when off; resume before rendering. No pin changes.
- Do not merge until automated gates and all four targets pass; physical testing of three-device migration and settings compatibility remains required before recommending a flash. Back up DYA bindings and retain known-working original UF2s. Never use settings-reset as an ordinary update.

This is a candidate; tests and build results must be recorded independently. No changes to the Cornix maintenance branch.

Compatibility correction: the legacy Sofle shield duplicated the nice!nano board's EXT_POWER node (same P0.13, active-high, 50 ms). Zephyr 4.1 generates identical macro names for the two nodes. Remove only the duplicate; the original board node, GPIO, delay, and EXT_POWER settings name remain. The baseline test reconstructs and verifies the exact old bytes. Deep sleep timeout and debounce belong only to the two physical halves. Freeze the actual Zephyr 4.1 revision 10ba6d0cb38bc3d258775d27982f707599320085 and keep the core's imported HAL/LVGL/Studio overrides.

# Sofle Firmware

This branch maintains **Sofle with the original nice!nano v2 hardware**. Cornix is maintained independently on `cornix-v3.0.0-dongle`. Do not mix firmware images between the two keyboards.

## Download firmware

Open the latest successful **Build Sofle firmware** run in [GitHub Actions](https://github.com/Dawn1Ocean/zmk-sofle-dongle/actions/workflows/build.yml), then download the `firmware` artifact.

| File | Target |
|---|---|
| `eyelash_sofle_central_dongle_oled.uf2` | USB dongle with OLED |
| `eyelash_sofle_peripheral_left.uf2` | Left half |
| `eyelash_sofle_peripheral_right.uf2` | Right half |
| `eyelash_sofle_settings_reset.uf2` | Settings reset utility; not for routine upgrades |

For routine upgrades, flash only the matching normal UF2. **Do not use the settings-reset image as a normal firmware update**: it clears saved device settings. Back up your DYA Studio keymap before upgrading.

## Features

- ZMK Studio and DYA Studio keymap support.
- DYA Studio runtime input processors, macros, Combos and Keymap Stream, as enabled by the current build.
- Dongle OLED status, battery and layer display, with dimming, blanking, wake and pixel shifting.
- Explicit left/right half identity and battery status.

DYA Studio: <https://studio.dya.cormoran.works/>

## Updates and troubleshooting

- Verify that the artifact came from the Sofle workflow and flash each file to its matching device.
- Routine upgrades do not require clearing Bluetooth bonds or using settings-reset firmware.
- If a problem appears, record the firmware commit and the exact device behavior first. Do not start by erasing settings.
- Upstream upgrades must start on a dedicated branch from the current `main` and pass upstream preflight, regression tests, all firmware builds and physical acceptance before merging.

## Keymap

![Sofle keymap](keymap-drawer/eyelash_sofle.svg)

## Maintenance branches

- `main`: Sofle.
- `cornix-v3.0.0-dongle`: Cornix, with separate hardware configuration and firmware artifacts.

[中文](README.md) · [Upstream maintenance](docs/upstream-upgrades.md)

# Cornix v3.0.0 Firmware

This branch maintains **Cornix v3.0.0 with the external USB dongle**. Sofle is maintained independently on `main`. The two firmware families have different hardware definitions, build targets and UF2 images; do not mix them.

## Download firmware

Open the latest successful **Build Cornix firmware** run in [GitHub Actions](https://github.com/Dawn1Ocean/zmk-sofle-dongle/actions/workflows/build.yml), then download the `firmware` artifact.

| File | Target |
|---|---|
| `cornix_dongle_nosd.uf2` | USB dongle (nice!nano v2, no-SoftDevice layout) |
| `cornix_left_for_dongle_nosd.uf2` | Cornix left half |
| `cornix_right_nosd.uf2` | Cornix right half |
| `reset_nicenano_nosd.uf2` | Dongle settings-reset utility |
| `cornix_reset_nosd.uf2` | Right-half settings-reset utility |

For routine upgrades, flash only the first three normal images to their matching devices. **The two reset images are recovery utilities for cases where clearing saved settings is intentional**, not routine update firmware. Back up your DYA Studio keymap before upgrading.

## Features

- External dongle acts as BLE Central; both Cornix halves act as peripherals.
- Dongle OLED reports left/right identity, battery, connection state and active layer.
- OLED dimming, blanking, wake and gentle pixel shifting.
- Cornix status indicators, DYA Studio keymap editing, runtime macros, Combos and Keymap Stream.
- Normal and reset images use the matching no-SoftDevice build configuration.

DYA Studio: <https://studio.dya.cormoran.works/>

## Updates and troubleshooting

- Download artifacts from the Cornix workflow and flash the dongle, left half and right half by filename.
- Routine upgrades do not require clearing Bluetooth bonds or saved settings.
- If connection, battery or OLED behavior is abnormal, first record the affected device, connection order, firmware commit and reproduction steps. Do not begin by flashing a reset image.
- Upstream upgrades must start on a dedicated branch from `cornix-v3.0.0-dongle` and pass compatibility preflight, regression tests, all five firmware targets and three-device physical acceptance before merging.

## Keymap

![Cornix keymap](keymap-drawer/cornix.svg)

## Maintenance branches

- `cornix-v3.0.0-dongle`: Cornix.
- `main`: Sofle. Do not target Cornix pull requests at `main`.

[中文](README.md) · [Upstream upgrade procedure](docs/upstream-upgrades.md)

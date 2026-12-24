# Cornix dependency patch index

Local patch implementations live in [`zephyr/`](../zephyr), and
[`zephyr/CMakeLists.txt`](../zephyr/CMakeLists.txt) invokes them during configuration
of the fetched west dependencies. They do not edit an upstream GitHub repository.
The configuration repository is the maintained source of each local change.

[`scripts/patch-manifest.json`](../scripts/patch-manifest.json) is the machine-readable
inventory: application order, script, fixture targets, workspace arguments,
prerequisites, purpose, guards and removal conditions.
[`scripts/regression-fixtures.json`](../scripts/regression-fixtures.json) maps the
ten fixture names to exact repositories, fixed commits, source paths, Git blob SHAs
and byte sizes. [`scripts/check_upstream.py`](../scripts/check_upstream.py) verifies
this inventory and exercises the patches in a temporary west-shaped workspace.

## Patch order and ownership

The order below matches the CMake invocation order across the union of normal build
targets. A particular target applies only the patches enabled by its configuration.

| Order / patch ID | Script | Upstream fixtures | Current purpose |
| --- | --- | --- | --- |
| 1 / `split_scan_recovery` | `zephyr/patch_split_central.py` | `central.c` | Recover failed split scanning and release the peripheral slot after a failed scan stop. |
| 2 / `display_pause` | `zephyr/patch_display_pause.py` | `display_main.c` | Expose display pause/resume hooks and suppress a tick queued before successful OLED blanking. |
| 3 / `oled_layout` | `zephyr/patch_oled_layout.py` | `custom_status_screen.c` | Give existing widgets a safe one-pixel movement margin for OLED shifting. |
| 4 / `rgb_power_battery` | `zephyr/patch_rgbled_spi_pm.py` | `rgb_widget.c`, `battery.c` | Suspend/resume the dedicated indicator SPI controller, retain valid zero samples, and keep LED filtering private. |
| 5 / `stable_layer_names` | `zephyr/patch_dongle_layer_order.py` | `layer_status.c` | Convert the active layer index to its stable ID before resolving the displayed name after Studio reordering. |
| 6 / `rpc_warnings` | `zephyr/patch_rpc_warnings.py` | `event_manager.h`, `studio_custom.h`, `settings_rpc_handler.c` | Supply the relay declaration and correct custom RPC sequence/return types. |
| 7 / `half_identity_status` | `zephyr/patch_half_status.py` | `central.c`, `battery_status.c` | Feed explicit half identity and valid battery events into the local state model and install the `D`/`L`/`R` widget. |

`half_identity_status` depends on `split_scan_recovery` and follows it on the shared
`central.c` target. The remaining patches affect separate files, except that the
RGB battery patch spans both the RGB module and core battery source. The complete
inventory covers four projects: `zmk`, `zmk-dongle-display`, `zmk-rgbled-widget` and
`zmk-module-settings-rpc`.

## Guards and upstream removal decisions

| Patch | Source guard | Review before removing or replacing it |
| --- | --- | --- |
| Split scan recovery | Exact contexts and verification of installed marker fragments | Verify upstream handles failed scans, scan flags and slot cleanup, then repeat both-half disconnect/reconnect tests. |
| Display pause | Full original/patched source hashes and exact contexts | Move `oled_idle.c` to an equivalent upstream pause/resume API and verify serialized display transitions and queued-tick handling. |
| OLED layout | Byte-exact original/patched hashes | Port the local shift module to an equivalent content-parent or layout hook and verify every widget at all shift positions, including feature-disabled behavior. |
| RGB power and battery | Original-source hashes after reversing the known edits; validate both inputs before either write | Preserve all required SPI transitions, first valid zero handling and shared-event isolation. Keep the lifecycle and failure-path tests. |
| Stable layer names | Unique old/new lookup expression, plus the reviewed fixture lock | Confirm the selected core/display APIs already use the correct stable ID and test renamed/reordered layers. |
| RPC declarations/types | Exact replacement contexts, idempotence and reviewed fixture lock | Review the core and settings RPC targets individually. Equivalent declarations/types and successful compilation may make only part of this script redundant. |
| Half identity/status | Exact central hook contexts and installed markers; full original battery-widget hash; validate both inputs before writing | Preserve identity, subscription-ready, session/reconnect and measured-battery behavior when adopting upstream hooks or a widget extension. Review upstream widget changes before retaining a local replacement. |

Some patches intentionally reject any change to their original source hash; others
check narrower contexts. The strict current fixture lock protects the complete
reviewed input set for CI. A candidate commit that happens to match a narrow patch
context still needs review of the rest of the upstream change.

The legacy RPC script writes target files in sequence. If a later target is rejected,
earlier targets may already be patched in that working tree. The preflight checker
uses a disposable workspace and restores failed patch writes there; use a clean
west checkout for actual upgrade builds. Do not interpret a nonzero patch result as
proof that an arbitrary reused dependency checkout remains unmodified.

## Verification and upgrades

Run from the repository root:

```sh
python3 -m pip install -r scripts/requirements-ci.txt
python3 scripts/check_upstream.py --report upstream_report.json --markdown upstream_report.md
python3 scripts/run_regression.py --report regression_report.json
```

The preflight applies every indexed patch twice and rejects unlisted writes or a
second-pass byte change. The regression suite additionally checks bad contexts,
fixture identity and the existing host behavior models. Use `--fixture-dir DIR`
with the complete ten-file fixture set for a verified offline run.

For new upstream revisions, use the repeatable `--candidate PROJECT=SHA` option
and inspect both `status` and `patch_application`. Any changed revision or indexed
file produces nonzero `needs_review`, even if every patch applies. The checker does
not update dependency pins or hashes, automatically delete superseded patches,
build firmware, or certify modules outside this inventory.

Follow [the upstream upgrade procedure](../docs/upstream-upgrades.md) for adoption,
full CI and three-device acceptance. Cornix PRs target `cornix-v3.0.0-dongle`.
`main` and the repository's default-branch setting belong to the other keyboard
and remain unchanged. This index and its CI checks add no runtime work or required
firmware reflash.

# Cornix upstream upgrades

This procedure keeps dependency upgrades reviewable and isolates Cornix maintenance
from the other keyboard in this repository. The checker detects patch drift and
idempotence problems before the firmware build. It cannot guarantee conflict-free
future merges, compatible upstream APIs, or correct behavior on physical hardware.

The current maintenance work changes CI, tests and documentation only. Build 61
runtime sources, keymap, OLED behavior and dependency revisions are retained. A
user already running that firmware does not need to flash again for this change.

## Branch ownership

| Branch or reference | Purpose | Required handling |
| --- | --- | --- |
| `main` / repository default branch | Firmware for another keyboard | Leave its contents, name and default-branch setting unchanged. Never target it with a Cornix PR. |
| `cornix-v3.0.0-dongle` | Long-term Cornix maintenance base | Target Cornix PRs here explicitly. Create future Cornix upgrade branches from this base. |
| `cornix/maintenance/upstream-checks` | This CI and maintenance candidate | Starts from Build 61, commit `df85efd57ff341a0b7f82e89ccb05e6e38a0677e`; PR base is `cornix-v3.0.0-dongle`. |
| `fix/cornix-zephyr-4-1-peripheral-build` | Existing Cornix development branch | Its existing push-build route remains available. It does not replace the long-term maintenance base. |
| `cornix/upgrade/<name>` | A future dependency upgrade | Create from the current Cornix maintenance base, then open a PR back to that base. |
| `refs/pull/<number>/merge` | GitHub's proposed merge of a PR into its target | Use the default PR checkout so checks cover integration with the Cornix base. |

For a future upgrade, an isolated Git worktree avoids switching an existing checkout.
Replace the sample branch suffix and destination with names for that upgrade:

```sh
git fetch origin cornix-v3.0.0-dongle
git worktree add -b cornix/upgrade/zmk-YYYYMMDD ../cornix-upgrade origin/cornix-v3.0.0-dongle
```

The current maintenance candidate is an exception to the branch-creation step
because its source is the completed Build 61 commit. After it is integrated, use
the updated Cornix maintenance base for subsequent changes. Do not merge `main`
into Cornix as a dependency-update mechanism.

## CI events and gates

[`.github/workflows/build.yml`](../.github/workflows/build.yml) limits Cornix events
and checks their scope before building:

| Event | Accepted scope |
| --- | --- |
| Push | `cornix-v3.0.0-dongle` or `fix/cornix-zephyr-4-1-peripheral-build` |
| Pull request | PRs targeting `cornix-v3.0.0-dongle` |
| Manual `workflow_dispatch` | Either named push branch, or a branch beginning with `cornix/` |

`main` is rejected by the Cornix manual-dispatch guard. Candidate branches do not
have a duplicate push trigger; their normal validation route is the Cornix PR.
Do not override `actions/checkout` with the PR's head SHA: the default
`refs/pull/<number>/merge` checkout tests the candidate together with its target
branch. The reusable build must use the same event reference.

The job order is:

1. Check branch scope and run the upstream patch preflight.
2. Run the complete host regression suite.
3. Build all five entries in [`build.yaml`](../build.yaml): dongle, left, right,
   Cornix settings-reset and nice!nano settings-reset.
4. Validate the combined UF2 artifact with [`scripts/validate_uf2.py`](../scripts/validate_uf2.py).

A preflight or regression failure blocks compilation. UF2 validation checks the
expected filenames, format, MCU family, block sequence and normal-image application
address ranges. It does not establish correct peripheral behavior, settings-reset
semantics, radio reliability or actual battery current.

## What the patch checker covers

The machine-readable sources of truth are
[`scripts/patch-manifest.json`](../scripts/patch-manifest.json),
[`scripts/regression-fixtures.json`](../scripts/regression-fixtures.json) and
[`config/west.yml`](../config/west.yml). The [human-readable patch index](../patches/README.md)
explains each patch's purpose and removal condition.

There are seven indexed patch scripts, ten distinct upstream source files and four
covered projects:

| Project / repository | Reviewed commit | Indexed source files |
| --- | --- | --- |
| `zmk` / `cormoran/zmk` | `e5c9b6915b56801193e359dd9bad4a167ce0d1b8` | `app/src/split/bluetooth/central.c`, `app/src/display/main.c`, `app/src/battery.c`, `app/include/zmk/event_manager.h`, `app/include/zmk/studio/custom.h` |
| `zmk-dongle-display` / `englmaxi/zmk-dongle-display` | `2bb333f87136d33e94a49d86236ed9ec254a8060` | `boards/shields/dongle_display/custom_status_screen.c`, `boards/shields/dongle_display/widgets/layer_status.c`, `boards/shields/dongle_display/widgets/battery_status.c` |
| `zmk-rgbled-widget` / `hitsmaxft/zmk-rgbled-widget` | `a2b29334b8598d7351c1f4429c5c083b2c0a3bc5` | `src/widget.c` |
| `zmk-module-settings-rpc` / `cormoran/zmk-module-settings-rpc` | `78f86df9e6c5edaf57bef3ccbd7f360cfdf49291` | `src/studio/settings_rpc_handler.c` |

The current-lock check verifies each fixture's repository and full commit against
west, and verifies its size and Git blob identity against raw decoded bytes. It
checks the inventory contains every local `zephyr/patch_*.py` exactly once, covers
all ten fixture files and follows the invocation order in `zephyr/CMakeLists.txt`.
All patches are applied in order twice to a temporary west-shaped tree. The second
pass must leave bytes unchanged, and a patch may modify only its listed targets.
Failed patch writes are restored in that temporary tree; dependent checks are
reported as blocked. The real west checkout and fixture directory are not patched.

The checker covers the union of patches used by the normal build matrix; it does
not reproduce every target's Kconfig conditions. It also does not inspect all files
in the four projects. A core commit can change an API outside these ten files while
leaving every patch target byte-identical.

Other dependencies, including the Cornix board module, helpers, DYA input stream,
custom settings, macros, Combos and other runtime modules, are not comprehensively
covered by this inventory. `--candidate` rejects project names without indexed patch
targets. Such upgrades still require source/API review, the complete build and
hardware acceptance; an unchanged patch report is not evidence of whole-project
compatibility.

## Check the current lock

Run from this repository's root:

```sh
python3 -m pip install -r scripts/requirements-ci.txt
python3 scripts/check_upstream.py --report upstream_report.json --markdown upstream_report.md
python3 scripts/run_regression.py --report regression_report.json
```

By default, exact fixed sources are fetched through the GitHub Contents API. An
existing `GITHUB_TOKEN` is used if supplied. The decoder preserves original bytes;
do not rebuild fixtures by copying rendered text or normalizing line endings.

Both commands accept `--fixture-dir /path/to/fixtures` for offline use. That directory
must contain all ten files named by the lock and a `fixtures.json` identical to
`scripts/regression-fixtures.json`. Every source is still checked independently
against its recorded size and Git blob SHA. Missing fixtures, altered metadata or
byte drift fail before patch tests run.

The runner explicitly supplies this directory to both
`tests/test_patch_compatibility.py` and `tests/test_check_upstream.py`. It also runs
the existing display, LED, identity, state-transition and UF2 tests. Test discovery
does not silently skip a required suite.

## Check a proposed upstream commit

Keep the current lock intact for the initial comparison. Set the candidate value to
the full 40-character commit SHA you intend to review, not a branch or tag:

```sh
CORNIX_ZMK_CANDIDATE="replace-with-the-full-40-character-commit-sha"
python3 scripts/check_upstream.py --candidate "zmk=$CORNIX_ZMK_CANDIDATE" --report candidate_report.json --markdown candidate_report.md
```

Repeat `--candidate PROJECT=SHA` to examine coordinated changes to several indexed
projects. The repository and path remain those of the reviewed lock. Projects not
selected keep their original fixed metadata and bytes. Candidate mode compares
revisions and file contents, attempts the same two patch passes, and writes a report;
it never promotes a new commit into `west.yml`, rewrites a fixture lock or updates a
patch's expected hashes.

| Report `status` | Exit code | Meaning |
| --- | ---: | --- |
| `passed` | 0 | The selected inputs retain the reviewed revisions/bytes and every patch passes both applications. This is the expected current-lock result. |
| `needs_review` | 1 | At least one candidate revision or indexed file differs. This remains nonzero even if `patch_application` is `passed`, including a new commit whose ten indexed files are unchanged. Inspect the per-patch results as well. |
| `failed` | 1 | With no candidate drift, patch application, allowed-write checks or idempotence failed. |
| `error` | 2 | Input, lock, inventory, fetch, decoding or other execution validation failed. |

A candidate with failing patches still reports `needs_review` when its revision or
files changed; consult `patch_application`, `patches[].status`, pass diagnostics and
`blocked_by` in the JSON report. Do not treat the review status alone as proof that
patches applied. Supplying the already-pinned SHA is not an upgrade and may pass.

Offline candidate inspection additionally accepts
`--candidate-fixture-dir /path/to/candidate-fixtures`. It requires `--candidate` and
a separate `candidate.json` with `version: 1`, a `candidates` mapping equal to the CLI
selection, and all ten `files` entries using the same metadata fields as the fixed
lock. Selected entries carry their candidate revisions, exact blob SHAs and sizes;
unselected entries must retain their original metadata and bytes. The fixed
`--fixture-dir` and candidate directory serve different roles. Offline metadata is
checked for consistency and byte identity, but obtaining trustworthy candidate
bytes from the selected commits remains part of preparing that review input.

## Review and adopt an upgrade

1. **Create the Cornix upgrade branch.** Start from the current
   `cornix-v3.0.0-dongle`, keep `main` untouched, and record the exact proposed
   dependency commits and reason for the upgrade. Back up the current DYA keymap
   before any later device testing.
2. **Run candidate preflight before changing the current lock.** Review both the
   patch-target differences and the wider upstream changes: Zephyr/SDK assumptions,
   board definitions, BLE behavior, settings storage, Studio/RPC contracts and
   display/LED APIs can change outside the indexed files.
3. **Resolve each local patch deliberately.** If upstream now implements the same
   behavior, verify the equivalence and remove or narrow the redundant patch and
   its CMake invocation. Update the inventory and coverage tests together. Otherwise,
   adapt the patch and its tests to the reviewed new source. Do not merely replace
   an expected hash or weaken a context guard to obtain a green run. A patch-count or
   target-count change requires an explicit update to the checker/runner's reviewed
   inventory expectations as well.
4. **Promote reviewed dependency metadata together.** Update `config/west.yml`, the
   exact-byte fixture lock, relevant patch guards and regression expectations in
   the same upgrade. Fetch every affected original source from the new pinned
   commit; preserve its raw bytes. Record why each changed fixture or removed patch
   is safe. The checker does not perform this promotion automatically.
5. **Build from a clean west checkout.** Create a fresh west workspace for the
   upgrade branch and its `config/west.yml`, then fetch dependencies with `west update`.
   Use the reviewed workflow/SDK environment. Confirm no prior CMake patch edits are
   present in the fetched modules before configuring. Reusing an already-patched
   workspace can hide or confuse a migration; use disposable dependencies rather
   than resetting a workspace that contains someone else's work.
6. **Run all automated gates.** Re-run fixed-lock preflight and the complete host
   suite against the promoted inputs, build all five targets, review normal/reset
   configurations, and validate the resulting five-file UF2 artifact. Open the PR
   explicitly against `cornix-v3.0.0-dongle`; require the checks on the proposed merge
   result. A local candidate preflight does not replace the PR build.
7. **Accept on the dongle and both halves.** Test the three normal images together
   using the checklist below. Keep reset images separate from the normal delivery;
   do not flash reset images merely as a routine upgrade step. Record the tested
   firmware commit, CI run and hardware results before approving the upgrade.

## Three-device acceptance

The complete procedure combines host tests, compilation and physical checks. Use the
existing behavior described in [maintenance.md](maintenance.md) as the baseline.

- Confirm saved DYA bindings, layer order, Bluetooth pairing and settings survive a
  normal upgrade. Verify Mute, left/right modifiers, the two momentary layer keys,
  both press orders for Extra, and the return to the remaining parent/Base layer.
- Check dongle USB input and suspend/resume, both halves reconnecting in either
  order, independent power cycling, out-of-range recovery and sleep/wake. Confirm
  stale replies or slot reuse do not swap the OLED's left/right labels.
- Check `D`/`L`/`R`, unknown and disconnected status, real zero, low-battery warning
  hysteresis, and LED indications. Device tests must distinguish unknown data from
  an actual measurement; fixture tests do not establish measured current draw.
- Inspect the existing 128-by-64 OLED at every one-pixel position with long layer
  names, full battery percentages, warning states and cat frames. Check two-minute
  dimming, input brightness restore, thirty-minute blanking and wake without a burst
  of missed animation/shift activity.
- Exercise DYA connectivity and the enabled macro, Combo, input-stream and settings
  functions. Review logs or symptoms for API mismatches outside the patch inventory.
- If power behavior is part of the upgrade, compare reproducible idle/wake scenarios
  on hardware. Battery percentages alone do not measure current or battery life.

Retain the prior known-working normal firmware and its source commit for rollback.
Do not promise zero conflicts or automatic compatibility on the next upstream
release: the workflow makes changes visible and testable, while review and hardware
acceptance determine whether an upgrade is ready.

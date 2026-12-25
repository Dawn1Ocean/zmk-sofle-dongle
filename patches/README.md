# Sofle local patch index
The machine-readable inventory is scripts/patch-manifest.json. All eight
patches are checked with byte-exact upstream fixtures and applied twice in an
isolated temporary workspace before any firmware compilation. Shared Cornix
implementations retain internal cornix_ identifiers, but the runtime module is
enabled only for the three original Sofle shields; identity uses those shields.
Native Sofle RGB uses patch_sofle_rgb_pm.py, not the Cornix indicator driver.
Read docs/upstream-upgrades.md for safe upstream promotion.

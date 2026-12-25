"""Verify first successful battery sample readiness and BAS initialization."""
import argparse
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("battery_initial_patch", ROOT / "zephyr/patch_battery_initial_sample.py")
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)
rgb_spec = importlib.util.spec_from_file_location("rgb_patch", ROOT / "zephyr/patch_rgbled_spi_pm.py")
rgb_patch = importlib.util.module_from_spec(rgb_spec)
rgb_spec.loader.exec_module(rgb_patch)

class BatteryInitialSampleTests(unittest.TestCase):
    source = ""

    def test_first_sample_and_default_100_are_not_treated_as_already_valid(self):
        result = patch.patch_battery(self.source)
        self.assertIn("static bool battery_state_initialized;", result)
        self.assertIn("bool first_update = !battery_state_initialized;", result)
        self.assertIn("if (first_update || last_state_of_charge != state_of_charge.val1)", result)
        self.assertIn("battery_state_initialized = true;", result)
        self.assertIn("if (first_update || bt_bas_get_battery_level() != last_state_of_charge)", result)
        self.assertIn("cornix_half_status_local_battery_sample((uint8_t)state_of_charge.val1);", result)
        self.assertIn("state_of_charge.val1 >= 0 && state_of_charge.val1 <= 100", result)
        self.assertEqual(patch.patch_battery(result), result)
        self.assertEqual(patch.unpatch_battery(result), self.source)

    def test_composes_with_existing_rgb_battery_patch(self):
        rgb = rgb_patch.patch_core_battery(self.source)
        combined = patch.patch_battery(rgb)
        self.assertIn(patch.RGB_MARKER, combined)
        self.assertIn(patch.MARKER, combined)
        self.assertEqual(patch.patch_battery(combined), combined)
        self.assertEqual(patch.unpatch_battery(combined), rgb)
        self.assertEqual(rgb_patch.patch_core_battery(combined), combined)

    def test_source_drift_fails_closed(self):
        with self.assertRaises(ValueError):
            patch.patch_battery(self.source + "\n")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--battery-source", type=Path, required=True)
    args, remaining = parser.parse_known_args()
    BatteryInitialSampleTests.source = args.battery_source.read_text()
    unittest.main(argv=[sys.argv[0], *remaining])

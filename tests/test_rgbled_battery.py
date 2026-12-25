"""Compile real patched LED/core functions to check sample validity and isolation.

Run: python tests/test_rgbled_battery.py PINNED_WIDGET_C PINNED_CORE_BATTERY_C
"""

import importlib.util
from hashlib import sha1
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rgb_patch", ROOT / "zephyr" / "patch_rgbled_spi_pm.py")
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)
battery_spec = importlib.util.spec_from_file_location("battery_initial_patch", ROOT / "zephyr" / "patch_battery_initial_sample.py")
battery_patch = importlib.util.module_from_spec(battery_spec)
battery_spec.loader.exec_module(battery_patch)


def read_blob(path, expected):
    data = path.read_bytes()
    actual = sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
    if actual != expected:
        raise AssertionError("Fixture does not match pinned Git blob: " + str(path))
    return data.decode("utf-8")


def function(source, declaration):
    start = source.index(declaration + " {")
    braces = 0
    for index in range(source.index("{", start), len(source)):
        if source[index] == "{":
            braces += 1
        elif source[index] == "}":
            braces -= 1
            if braces == 0:
                return source[start : index + 1] + "\n"
    raise AssertionError("Unclosed function")


class LedBatteryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.core = read_blob(CORE, "811baf8e9bd9a10e5f6c18f2b1b4e09d8eceb3e4")
        cls.widget = read_blob(WIDGET, "8cb1abe2aeba0e16d4d8f53cebc53d3309f2918e")
        cls.patched_core = battery_patch.patch_battery(patch.patch_core_battery(cls.core))
        cls.patched_widget = patch.patch_widget(cls.widget)

    def test_core_hook_is_idempotent_and_rejects_drift(self):
        self.assertEqual(patch.patch_core_battery(self.patched_core), self.patched_core)
        self.assertEqual(battery_patch.patch_battery(self.patched_core), self.patched_core)
        with self.assertRaises(ValueError):
            patch.patch_core_battery(self.core + "\n")
        with self.assertRaises(ValueError):
            patch.patch_core_battery(self.patched_core.replace("level);", "level + 1);", 1))

    def compile_and_run(self, central=False):
        declarations = [
            "static int indicate_battery_enhanced(void)",
            "void indicate_battery(void)",
            "static int led_battery_listener_cb(const zmk_event_t *eh)",
        ]
        actual = patch.NEW_BATTERY_CACHE + "\n" + "\n".join(
            function(self.patched_widget, name) for name in declarations
        ) + "\n" + function(self.patched_core, "static int zmk_battery_update(const struct device *battery)")
        self.assertIn(patch.NEW_BATTERY_CACHE, self.patched_widget)
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            (temp / "extracted_battery.c").write_text(actual)
            executable = temp / "led_battery_test"
            command = ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(temp)]
            if central:
                command.append("-DTEST_CENTRAL=1")
            command += [str(ROOT / "tests" / "rgbled_battery_lifecycle.c"), "-o", str(executable)]
            compiled = subprocess.run(command, text=True, capture_output=True)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)
            result = subprocess.run([str(executable)], text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return result.stdout

    def test_success_failure_zero_range_charging_and_event_isolation(self):
        self.assertIn("RGB battery: 12 lifecycle and isolation cases passed", self.compile_and_run())

    def test_central_build_does_not_run_half_led_hook(self):
        self.assertIn("RGB battery: central hook excluded", self.compile_and_run(central=True))


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Usage: test_rgbled_battery.py PINNED_WIDGET_C PINNED_CORE_BATTERY_C")
    CORE = Path(sys.argv.pop())
    WIDGET = Path(sys.argv.pop())
    unittest.main(verbosity=2)

"""Guarded patch and compiled lifecycle tests for the pinned RGB widget.

Run: python tests/test_rgbled_spi_pm.py /path/to/pinned/upstream/widget.c
The upstream file is supplied explicitly; tests never fetch or vendor it.
"""

import importlib.util
from hashlib import sha1
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
PATCH = ROOT / "zephyr" / "patch_rgbled_spi_pm.py"
spec = importlib.util.spec_from_file_location("rgb_spi_patch", PATCH)
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)


def extract_function(source, declaration):
    start = source.index(declaration + " {")
    brace = source.index("{", start)
    depth = 0
    for end in range(brace, len(source)):
        if source[end] == "{":
            depth += 1
        elif source[end] == "}":
            depth -= 1
            if depth == 0:
                return source[start : end + 1] + "\n"
    raise AssertionError("Function not closed: " + declaration)


class RgbSpiPmTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        raw = UPSTREAM.read_bytes()
        blob = sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
        if blob != "8cb1abe2aeba0e16d4d8f53cebc53d3309f2918e":
            raise AssertionError("Fixture does not match the pinned Git blob byte for byte")
        cls.source = raw.decode("utf-8")
        cls.patched = patch.patch_widget(cls.source)

    def test_round_trip_is_idempotent(self):
        self.assertEqual(patch.patch_widget(self.patched), self.patched)
        self.assertEqual(self.patched.count(patch.MARKER), 1)

    def test_upstream_drift_is_rejected(self):
        with self.assertRaises(ValueError):
            patch.patch_widget(self.source + "\n/* changed upstream */\n")

    def test_partial_patch_is_rejected(self):
        changed = self.patched.replace("return -ENODEV;", "return -EIO;", 1)
        with self.assertRaises(ValueError):
            patch.patch_widget(changed)

    def test_drift_outside_patch_is_rejected(self):
        with self.assertRaises(ValueError):
            patch.patch_widget(self.patched + "\n/* changed elsewhere */\n")

    def test_cli_does_not_write_rejected_input(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "widget.c"
            changed = self.source + "\n/* local change */\n"
            target.write_text(changed)
            result = subprocess.run([sys.executable, str(PATCH), str(target)], capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(target.read_text(), changed)

    def test_cli_second_pass_preserves_bytes(self):
        with tempfile.TemporaryDirectory() as temp:
            target = Path(temp) / "widget.c"
            target.write_text(self.source)
            for _ in range(2):
                result = subprocess.run(
                    [sys.executable, str(PATCH), str(target)], check=True, capture_output=True, text=True
                )
                self.assertIn("Cornix RGB SPI power-management hooks verified", result.stdout)
                self.assertEqual(target.read_text(), self.patched)

    def test_real_c_lifecycle_and_faults(self):
        declarations = [
            "static bool ws2812_strip_is_black_locked(void)",
            "static bool ws2812_strip_can_power_off_locked(void)",
            "static int ws2812_spi_pm_locked(enum pm_device_action action)",
            "static int ws2812_power_off_locked(void)",
            "static void ext_power_off_handler(struct k_work *work)",
            "static int ensure_ext_power_on_locked(void)",
            "static int ws2812_update_strip_locked(void)",
            "static void ws2812_strip_init(void)",
            "static void schedule_led_update(void)",
            "static void led_timeout_handler(struct k_work *work)",
            "static void indicate_connectivity_cb(struct k_work *work)",
            "static int led_activity_listener_cb(const zmk_event_t *eh)",
        ]
        extracted = "\n".join(extract_function(self.patched, entry) for entry in declarations)
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            (temp / "extracted_widget.c").write_text(extracted)
            binary = temp / "rgb_pm_tests"
            result = subprocess.run(
                ["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", str(temp),
                 str(ROOT / "tests" / "rgbled_spi_pm_lifecycle.c"), "-o", str(binary)],
                capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("RGB SPI PM: 14 lifecycle and fault cases passed", result.stdout)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: test_rgbled_spi_pm.py PATH_TO_PINNED_UPSTREAM_WIDGET_C")
    UPSTREAM = Path(sys.argv.pop())
    unittest.main(verbosity=2)

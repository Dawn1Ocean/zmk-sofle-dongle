"""Checked OLED layout patch plus actual C shift lifecycle and object bounds.

Run with --screen-source pointing to the exact pinned custom_status_screen.c.
The C harness models LVGL object geometry/timer calls, not physical pixels.
"""

import argparse
from hashlib import sha1, sha256
import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("patch_oled_layout", ROOT / "zephyr/patch_oled_layout.py")
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)


def without_includes(source):
    return re.sub(r"^#(?:include|pragma)[^\n]*\n", "", source, flags=re.MULTILINE)


class OledShiftTests(unittest.TestCase):
    source = b""

    def test_patch_exact_bytes_and_idempotence(self):
        blob = b"blob " + str(len(self.source)).encode() + b"\0" + self.source
        self.assertEqual(len(self.source), 3552)
        self.assertEqual(sha1(blob).hexdigest(), "147f8d24b604621426a7243183e284ee1dcab1eb")
        result = patch.patch_layout(self.source)
        self.assertEqual(sha256(result).hexdigest(), patch.PATCHED_SHA256)
        self.assertEqual(patch.patch_layout(result), result)
        self.assertEqual(result.count(patch.MARKER), 1)
        self.assertEqual(result.count(b", content);"), 7)
        self.assertIn(b"LV_ALIGN_BOTTOM_RIGHT, 0, 5", result)
        self.assertLess(result.index(b"#include <cornix/oled_shift.h>"),
                        result.index(b"#if IS_ENABLED("))

    def test_changed_upstream_or_patch_fails_closed(self):
        result = patch.patch_layout(self.source)
        variants = (
            self.source + b"\n",
            self.source.replace(b"\n", b"\r\n"),
            self.source.replace(b"0, -7", b"0, -8"),
            result + b"\n",
            result.replace(b"0, -6", b"0, -7"),
        )
        for source in variants:
            with self.subTest(sha256=sha256(source).hexdigest()):
                with self.assertRaises(ValueError):
                    patch.patch_layout(source)

    def test_cli_preserves_bytes_and_rejected_input(self):
        with tempfile.TemporaryDirectory(prefix="cornix-oled-patch-") as directory:
            path = Path(directory) / "custom_status_screen.c"
            path.write_bytes(self.source)
            command = [sys.executable, str(ROOT / "zephyr/patch_oled_layout.py"), str(path)]
            for _ in range(2):
                result = subprocess.run(command, capture_output=True, text=True, check=True)
                self.assertIn("Cornix OLED pixel-shift layout hooks verified", result.stdout)
                self.assertEqual(path.read_bytes(), patch.patch_layout(self.source))
            changed = path.read_bytes() + b"\r\n"
            path.write_bytes(changed)
            result = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_bytes(), changed)

    def build_and_run(self, screen, enabled, panel_width=128, expect_failure=False):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A C compiler is required for the OLED shift checks")
        harness = (ROOT / "tests/oled_shift_lifecycle.c").read_text()
        header = without_includes((ROOT / "zephyr/include/cornix/oled_shift.h").read_text())
        code = without_includes((ROOT / "zephyr/oled_shift.c").read_text()) if enabled else ""
        source = harness.replace("/* CORNIX_OLED_SHIFT_HEADER */", header)
        source = source.replace("/* CORNIX_OLED_SHIFT_SOURCE */", code)
        source = source.replace("/* CORNIX_STATUS_SCREEN_SOURCE */", without_includes(screen.decode()))
        with tempfile.TemporaryDirectory(prefix="cornix-oled-shift-") as directory:
            test_c = Path(directory) / "shift_state.c"
            binary = Path(directory) / "shift_state"
            test_c.write_text(source)
            command = [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                       "-Wno-unused-parameter", "-Wno-unused-function",
                       f"-DTEST_SHIFT_ENABLED={int(enabled)}", f"-DTEST_PANEL_WIDTH={panel_width}",
                       str(test_c), "-o", str(binary)]
            result = subprocess.run(command, capture_output=True, text=True)
            if expect_failure:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("reviewed 128x64 panel", result.stderr)
                return ""
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return result.stdout

    def test_actual_c_lifecycle_and_layout_bounds(self):
        output = self.build_and_run(patch.patch_layout(self.source), enabled=True)
        self.assertIn("OLED shift C checks passed", output)
        self.assertIn("OLED shift C checks passed", self.build_and_run(patch.patch_layout(self.source), enabled=True, panel_width=129))

    def test_feature_disabled_matches_original_layout(self):
        before = self.build_and_run(self.source, enabled=False)
        after = self.build_and_run(patch.patch_layout(self.source), enabled=False)
        self.assertEqual(after, before)

    def test_unreviewed_panel_size_is_rejected(self):
        self.build_and_run(patch.patch_layout(self.source), enabled=True,
                           panel_width=132, expect_failure=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screen-source", required=True, type=Path)
    args, remaining = parser.parse_known_args()
    OledShiftTests.source = args.screen_source.read_bytes()
    unittest.main(argv=[sys.argv[0], *remaining])

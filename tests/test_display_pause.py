"""Host checks for the checked display patch and the actual OLED idle C code.

Run with --core-source pointing to the pinned app/src/display/main.c. The upstream
file is supplied separately so the config repository does not copy ZMK sources.
"""

import argparse
from hashlib import sha1, sha256
import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("patch_display_pause", ROOT / "zephyr/patch_display_pause.py")
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)


def function(source, name):
    start = source.index("void " + name + "(")
    brace = source.index("{", start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


STUBS = (ROOT / "tests/oled_idle_stubs.h").read_text()
CASES = (ROOT / "tests/oled_idle_lifecycle.c").read_text()


class DisplayPauseTests(unittest.TestCase):
    source = ""

    def test_patch_is_exact_and_idempotent(self):
        raw = self.source.encode()
        git_blob = b"blob " + str(len(raw)).encode() + b"\0" + raw
        self.assertEqual(sha1(git_blob).hexdigest(), "a86bfad51ca3ca05afa2b30cd417e4a67075b8cd")
        result = patch.patch_display(self.source)
        self.assertEqual(sha256(result.encode()).hexdigest(), patch.PATCHED_SHA256)
        self.assertEqual(patch.patch_display(result), result)

    def test_changed_upstream_and_changed_patch_are_rejected(self):
        patched = patch.patch_display(self.source)
        for changed in (self.source + "\n/* upstream change */\n", patched + "\n", patched.replace("paused = true", "paused = false")):
            with self.assertRaises(ValueError):
                patch.patch_display(changed)

    def test_actual_c_display_state(self):
        compiler = shutil.which("cc")
        self.assertIsNotNone(compiler, "A C compiler is required for the display-state check")
        patched = patch.patch_display(self.source)
        core_code = "static bool cornix_display_updates_paused;\n" + "\n".join(
            function(patched, name)
            for name in ("display_tick_cb", "cornix_display_pause_updates", "cornix_display_resume_updates")
        )
        idle_code = (ROOT / "zephyr/oled_idle.c").read_text()
        self.assertEqual(idle_code.count("ZMK_SUBSCRIPTION("), 2)
        idle_code = re.sub(r"^#include[^\n]*\n", "", idle_code, flags=re.MULTILINE)
        with tempfile.TemporaryDirectory(prefix="cornix-oled-") as directory:
            test_c = Path(directory) / "display_state.c"
            executable = Path(directory) / "display_state"
            test_c.write_text(STUBS + core_code + "\n" + idle_code + CASES)
            for dim_enabled in (1, 0):
                with self.subTest(dim_enabled=dim_enabled):
                    subprocess.run([compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                                    "-Wno-unused-parameter", f"-DCONFIG_CORNIX_OLED_DIM={dim_enabled}",
                                    str(test_c), "-o", str(executable)], check=True)
                    subprocess.run([str(executable)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core-source", type=Path, required=True)
    args = parser.parse_args()
    DisplayPauseTests.source = args.core_source.read_bytes().decode("utf-8")
    unittest.main(argv=[__file__])

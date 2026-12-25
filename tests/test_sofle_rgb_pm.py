"""Exercise the actual patched native RGB work handlers with a host C compiler."""
import argparse
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
import sys

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("rgb_patch", ROOT / "zephyr/patch_sofle_rgb_pm.py")
patch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(patch)

def function(source, declaration):
    start = source.index(declaration)
    opening = source.index("{", start)
    depth = 0
    for end in range(opening, len(source)):
        if source[end] == "{":
            depth += 1
        elif source[end] == "}":
            depth -= 1
            if depth == 0:
                return source[start:end+1]
    raise ValueError("Unbalanced C function")

class RGBTests(unittest.TestCase):
    original = None

    def test_exact_patch_and_idempotence(self):
        out = patch.patch_rgb(self.original)
        self.assertNotEqual(out, self.original)
        self.assertEqual(patch.patch_rgb(out), out)
        with self.assertRaises(ValueError):
            patch.patch_rgb(self.original + b"\n")
        with self.assertRaises(ValueError):
            patch.patch_rgb(out + b"\n")

    def test_native_rgb_pm_lifecycle(self):
        patched = patch.patch_rgb(self.original).decode()
        body = "\n".join(function(patched, s) for s in (
            "static int sofle_rgb_pm(", "static void zmk_rgb_underglow_tick(",
            "static void zmk_rgb_underglow_off_handler(",
            "int zmk_rgb_underglow_on(", "int zmk_rgb_underglow_off("))
        harness = (ROOT / "tests/sofle_rgb_pm_lifecycle.c").read_text().replace("/* PATCHED_HANDLERS */", body)
        with tempfile.TemporaryDirectory() as d:
            src, exe = Path(d) / "rgb.c", Path(d) / "rgb"
            src.write_text(harness)
            build = subprocess.run(["cc","-std=c11","-Wall","-Wextra","-Werror","-Wno-unused-parameter",str(src),"-o",str(exe)],capture_output=True,text=True)
            self.assertEqual(build.returncode, 0, build.stderr)
            run = subprocess.run([str(exe)],capture_output=True,text=True)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rgb-source",type=Path,required=True)
    args, remaining = parser.parse_known_args()
    RGBTests.original = args.rgb_source.read_bytes()
    unittest.main(argv=[sys.argv[0],*remaining])

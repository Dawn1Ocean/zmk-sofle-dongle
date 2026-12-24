"""Exercise legacy patches against byte-exact files from the pinned dependencies.

Pass --fixture-dir DIR containing all ten sources and the reviewed fixtures.json.
Each subprocess edits an isolated temporary copy; the original fixtures stay intact.
"""

import argparse
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("run_regression", ROOT / "scripts/run_regression.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

RPC_TARGETS = {
    "event_manager.h": "zmk/app/include/zmk/event_manager.h",
    "studio_custom.h": "zmk/app/include/zmk/studio/custom.h",
    "settings_rpc_handler.c": "zmk-module-settings-rpc/src/studio/settings_rpc_handler.c",
}
RPC_CONTEXTS = {
    "event_manager.h": b"#include <zmk/split/transport/types.h>",
    "studio_custom.h": b"#include <proto/zmk/custom.pb.h>",
    "settings_rpc_handler.c": b'LOG_ERR("Failed to get subsystem index");\n        return -ENOENT;',
}


class LegacyPatchTests(unittest.TestCase):
    fixtures = None

    def source(self, name):
        return (self.fixtures / name).read_bytes()

    def run_patch(self, script, *paths):
        return subprocess.run([sys.executable, str(ROOT / "zephyr" / script),
                               *(str(path) for path in paths)],
                              capture_output=True, text=True, cwd=ROOT)

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def copy_rpc_sources(self, root):
        paths = {}
        for name, relative in RPC_TARGETS.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self.source(name))
            paths[name] = path
        return paths

    def test_layer_lookup_uses_stable_layer_id_and_is_idempotent(self):
        old = b".label = zmk_keymap_layer_name(index)"
        new = b".label = zmk_keymap_layer_name(zmk_keymap_layer_index_to_id(index))"
        original = self.source("layer_status.c")
        self.assertEqual(original.count(old), 1)
        with tempfile.TemporaryDirectory(prefix="cornix-layer-compat-") as temp:
            path = Path(temp) / "layer_status.c"
            path.write_bytes(original)
            first = self.run_patch("patch_dongle_layer_order.py", path)
            self.assert_success(first)
            patched = path.read_bytes()
            self.assertEqual(patched, original.replace(old, new, 1))
            self.assertNotIn(old, patched)
            self.assertEqual(patched.count(new), 1)
            second = self.run_patch("patch_dongle_layer_order.py", path)
            self.assert_success(second)
            self.assertEqual(path.read_bytes(), patched)

    def test_layer_lookup_rejects_missing_ambiguous_and_partial_context(self):
        original = self.source("layer_status.c")
        old = b".label = zmk_keymap_layer_name(index)"
        variants = {
            "missing": original.replace(old, b".label = changed_lookup(index)", 1),
            "ambiguous": original + b"\n" + old + b"\n",
            "partial": original.replace(old, b".label = zmk_keymap_layer_name(zmk_keymap_layer_index_to_id(index) )", 1),
        }
        for label, source in variants.items():
            with self.subTest(context=label), tempfile.TemporaryDirectory(prefix="cornix-layer-drift-") as temp:
                path = Path(temp) / "layer_status.c"
                path.write_bytes(source)
                result = self.run_patch("patch_dongle_layer_order.py", path)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Unexpected OLED layer-name lookup context", result.stderr)
                self.assertEqual(path.read_bytes(), source)

    def test_rpc_declarations_pointer_sequence_and_void_return_are_idempotent(self):
        with tempfile.TemporaryDirectory(prefix="cornix-rpc-compat-") as temp:
            root = Path(temp)
            paths = self.copy_rpc_sources(root)
            first = self.run_patch("patch_rpc_warnings.py", root / "zmk/app")
            self.assert_success(first)
            self.assertEqual(first.stdout.count("RPC warning patch verified:"), 3)
            patched = {name: path.read_bytes() for name, path in paths.items()}
            self.assertIn(b"#if IS_ENABLED(CONFIG_ZMK_SPLIT_ROLE_CENTRAL)\n"
                          b"int zmk_split_central_send_relay_event(struct zmk_split_relay_event_payload *payload);\n"
                          b"#endif", patched["event_manager.h"])
            header = patched["studio_custom.h"]
            self.assertIn(b"#include <stdint.h>\n#include <proto/zmk/custom.pb.h>", header)
            self.assertIn(b"static uintptr_t zmk_rpc_custom_subsystem_response_buffer_seq_", header)
            self.assertIn(b"const uintptr_t seq = (uintptr_t)*arg;", header)
            self.assertIn(b"(void *)(uintptr_t)++zmk_rpc_custom_subsystem_response_buffer_seq_", header)
            self.assertNotIn(b"static void *zmk_rpc_custom_subsystem_response_buffer_seq_", header)
            self.assertNotIn(b"const void *seq = (void *)*arg;", header)
            self.assertIn(b'LOG_ERR("Failed to get subsystem index");\n        return;',
                          patched["settings_rpc_handler.c"])
            self.assertNotIn(RPC_CONTEXTS["settings_rpc_handler.c"], patched["settings_rpc_handler.c"])
            second = self.run_patch("patch_rpc_warnings.py", root / "zmk/app")
            self.assert_success(second)
            self.assertEqual({name: path.read_bytes() for name, path in paths.items()}, patched)

    def test_rpc_rejects_missing_context_in_each_dependency(self):
        self.check_rpc_rejection(duplicate=False)

    def test_rpc_rejects_ambiguous_context_in_each_dependency(self):
        self.check_rpc_rejection(duplicate=True)

    def check_rpc_rejection(self, duplicate):
        for name, context in RPC_CONTEXTS.items():
            with self.subTest(target=name), tempfile.TemporaryDirectory(prefix="cornix-rpc-drift-") as temp:
                root = Path(temp)
                paths = self.copy_rpc_sources(root)
                original = paths[name].read_bytes()
                self.assertEqual(original.count(context), 1)
                changed = original + b"\n" + context + b"\n" if duplicate else original.replace(
                    context, b"/* Upstream patch context changed. */", 1)
                paths[name].write_bytes(changed)
                result = self.run_patch("patch_rpc_warnings.py", root / "zmk/app")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("Unexpected patch context", result.stderr)
                self.assertIn(str(paths[name]), result.stderr)
                # This legacy script writes targets in order. Only the rejected target
                # is guaranteed untouched; the checker runs it in a disposable workspace.
                self.assertEqual(paths[name].read_bytes(), changed)

    def test_battery_replacement_and_central_patch_are_idempotent(self):
        with tempfile.TemporaryDirectory(prefix="cornix-battery-compat-") as temp:
            root = Path(temp)
            central = root / "central.c"
            battery = root / "battery_status.c"
            central.write_bytes(self.source("central.c"))
            battery.write_bytes(self.source("battery_status.c"))
            first = self.run_patch("patch_half_status.py", central, battery)
            self.assert_success(first)
            self.assertEqual(battery.read_bytes(), (ROOT / "zephyr/cornix_battery_status.c").read_bytes())
            self.assertNotEqual(central.read_bytes(), self.source("central.c"))
            patched = (central.read_bytes(), battery.read_bytes())
            second = self.run_patch("patch_half_status.py", central, battery)
            self.assert_success(second)
            self.assertEqual((central.read_bytes(), battery.read_bytes()), patched)

    def test_battery_drift_is_rejected_before_either_target_is_written(self):
        original = self.source("battery_status.c")
        variants = {"newline": original + b"\n", "source": original + b"/* upstream change */\n"}
        for label, changed in variants.items():
            with self.subTest(change=label), tempfile.TemporaryDirectory(prefix="cornix-battery-drift-") as temp:
                root = Path(temp)
                central = root / "central.c"
                battery = root / "battery_status.c"
                central.write_bytes(self.source("central.c"))
                battery.write_bytes(changed)
                result = self.run_patch("patch_half_status.py", central, battery)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("battery widget", result.stderr.lower())
                self.assertEqual(central.read_bytes(), self.source("central.c"))
                self.assertEqual(battery.read_bytes(), changed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-dir", required=True, type=Path)
    args, remaining = parser.parse_known_args()
    lock = json.loads((ROOT / "scripts/regression-fixtures.json").read_text())
    runner.validate_lock(ROOT, lock)
    runner.verify_fixture_dir(args.fixture_dir, lock)
    LegacyPatchTests.fixtures = args.fixture_dir.resolve()
    unittest.main(argv=[sys.argv[0], *remaining])

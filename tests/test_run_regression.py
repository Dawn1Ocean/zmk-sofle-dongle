"""Check fixture byte preservation and one-pass test discovery without network."""

import base64
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("run_regression", ROOT / "scripts/run_regression.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class RunnerTests(unittest.TestCase):
    def setUp(self):
        self.raw = b"/* fixture with exactly one final newline */\n"
        self.entry = {
            "name": "sample.c", "project": "sample", "repository": "owner/sample",
            "revision": "a" * 40, "path": "src/sample.c",
            "blob_sha": runner.git_blob_sha(self.raw), "size": len(self.raw),
        }
        self.lock = {"version": 1, "files": [self.entry]}

    def test_download_preserves_bytes_and_checks_git_blob(self):
        response = {"type": "file", "path": self.entry["path"], "sha": self.entry["blob_sha"],
                    "size": len(self.raw), "encoding": "base64",
                    "content": base64.b64encode(self.raw).decode() + "\n"}
        with tempfile.TemporaryDirectory() as temp, patch.object(runner, "fetch_json", return_value=response):
            directory = Path(temp)
            runner.download_fixtures(directory, self.lock)
            self.assertEqual((directory / "sample.c").read_bytes(), self.raw)
            (directory / "sample.c").write_bytes(self.raw + b"\n")
            with self.assertRaises(ValueError):
                runner.verify_fixture_dir(directory, self.lock)

    def test_offline_metadata_must_match_reviewed_revision(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            (directory / "sample.c").write_bytes(self.raw)
            changed = json.loads(json.dumps(self.lock))
            changed["files"][0]["revision"] = "b" * 40
            (directory / "fixtures.json").write_text(json.dumps(changed))
            with self.assertRaises(ValueError):
                runner.verify_fixture_dir(directory, self.lock)

    def test_complete_lock_requires_all_ten_reviewed_sources(self):
        lock = json.loads((ROOT / "scripts/regression-fixtures.json").read_text())
        runner.validate_lock(ROOT, lock)
        self.assertEqual(len(lock["files"]), 10)
        for name in ("battery.c", "layer_status.c", "battery_status.c", "event_manager.h",
                     "studio_custom.h", "settings_rpc_handler.c"):
            with self.subTest(missing=name):
                incomplete = {"version": 1, "files": [entry for entry in lock["files"]
                                                       if entry["name"] != name]}
                with self.assertRaisesRegex(ValueError, "ten sources"):
                    runner.validate_lock(ROOT, incomplete)

    def test_added_fixtures_remain_pinned_to_west_repository_and_revision(self):
        lock = json.loads((ROOT / "scripts/regression-fixtures.json").read_text())
        for name in ("layer_status.c", "battery_status.c", "event_manager.h",
                     "studio_custom.h", "settings_rpc_handler.c"):
            for field, value in (("repository", "unreviewed/repository"), ("revision", "f" * 40)):
                with self.subTest(name=name, field=field):
                    changed = json.loads(json.dumps(lock))
                    entry = next(item for item in changed["files"] if item["name"] == name)
                    entry[field] = value
                    with self.assertRaises(ValueError):
                        runner.validate_lock(ROOT, changed)

    def test_explicit_and_new_tests_are_scheduled_once(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "tests").mkdir()
            names = set(runner.FIXTURE_TESTS) | {"test_future_behavior.py", "test_validate_uf2.py"}
            for name in names:
                (root / "tests" / name).touch()
            suites = runner.python_suites(root, root / "fixtures")
            self.assertEqual([name for name, _ in suites], sorted(names))
            self.assertEqual(len(suites), len(names))
            commands = dict(suites)
            self.assertEqual(len(commands["test_future_behavior.py"]), 2)
            self.assertIn("--core-source", commands["test_display_pause.py"])
            self.assertIn("--central-source", commands["test_half_status_recovery.py"])
            self.assertEqual(commands["test_oled_shift.py"][-2:],
                             ["--screen-source", str(root / "fixtures/custom_status_screen.c")])
            self.assertTrue(commands["test_sofle_rgb_pm.py"][-1].endswith("rgb_underglow.c"))
            for name in ("test_patch_compatibility.py", "test_check_upstream.py"):
                self.assertEqual(commands[name][-2:], ["--fixture-dir", str(root / "fixtures")])

    def test_missing_compatibility_suite_fails_discovery(self):
        for omitted in ("test_patch_compatibility.py", "test_check_upstream.py"):
            with self.subTest(omitted=omitted), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "tests").mkdir()
                for name in set(runner.FIXTURE_TESTS) - {omitted}:
                    (root / "tests" / name).touch()
                with self.assertRaisesRegex(ValueError, omitted):
                    runner.python_suites(root, root / "fixtures")


if __name__ == "__main__":
    unittest.main(verbosity=2)

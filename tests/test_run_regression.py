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
            self.assertTrue(commands["test_rgbled_battery.py"][-1].endswith("battery.c"))


if __name__ == "__main__":
    unittest.main(verbosity=2)

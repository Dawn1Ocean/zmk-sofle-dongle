"""Exercise the complete patch preflight with exact fixed and synthetic candidate files.

Pass --fixture-dir DIR containing the nine reviewed sources and fixtures.json.
Candidates change isolated copies; these tests do not access the network or edit
the dependency pins, source checkout, patch implementations or supplied fixtures.
"""

import argparse
import base64
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("cornix_check_upstream", ROOT / "scripts/check_upstream.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)
DISPLAY = "zmk-dongle-display"
NEW_SHA = "b" * 40


class UpstreamCheckTests(unittest.TestCase):
    fixtures = None

    @classmethod
    def setUpClass(cls):
        cls.lock = json.loads((ROOT / "scripts/regression-fixtures.json").read_text())
        checker.runner.validate_lock(ROOT, cls.lock)
        checker.runner.verify_fixture_dir(cls.fixtures, cls.lock)
        cls.baseline = {item["name"]: (cls.fixtures / item["name"]).read_bytes()
                        for item in cls.lock["files"]}

    def cli(self, *arguments):
        return subprocess.run([sys.executable, "-B", str(ROOT / "scripts/check_upstream.py"),
                               "--fixture-dir", str(self.fixtures), *(str(arg) for arg in arguments)],
                              cwd=ROOT, capture_output=True, text=True, timeout=30)

    def write_candidates(self, directory, candidates=None, changes=None):
        candidates = candidates or {DISPLAY: NEW_SHA}
        changes = changes or {}
        directory.mkdir(parents=True, exist_ok=True)
        receipt = {"version": 1, "candidates": candidates, "files": []}
        for entry in self.lock["files"]:
            data = changes.get(entry["name"], self.baseline[entry["name"]])
            (directory / entry["name"]).write_bytes(data)
            candidate = {**entry, "revision": candidates.get(entry["project"], entry["revision"])}
            receipt["files"].append(checker.file_record(data, candidate))
        (directory / "candidate.json").write_text(json.dumps(receipt))
        return receipt

    def response(self, entry, data=None):
        data = self.baseline[entry["name"]] if data is None else data
        return {"type": "file", "path": entry["path"], "encoding": "base64", "size": len(data),
                "sha": checker.runner.git_blob_sha(data), "content": base64.b64encode(data).decode()}

    def assert_all_patches_pass(self, report):
        self.assertEqual(report["patch_application"], "passed", report)
        self.assertEqual(len(report["patches"]), 8)
        self.assertEqual({name for item in report["patches"] for name in item["targets"]},
                         set(self.baseline))
        for item in report["patches"]:
            self.assertEqual(item["status"], "passed", item)
            self.assertTrue(item["idempotent"], item)
            self.assertEqual([trial["pass"] for trial in item["passes"]], [1, 2])
            self.assertEqual(item["passes"][1]["changed_files"], [])

    def test_fixed_chain_applies_in_cmake_order_twice_without_touching_inputs(self):
        paths = [path for path in (ROOT / "zephyr").rglob("*") if path.is_file()]
        paths += [ROOT / "config/west.yml", ROOT / "scripts/regression-fixtures.json",
                  ROOT / "scripts/patch-manifest.json"]
        paths += list(self.fixtures.glob("*"))
        before = {path: path.read_bytes() for path in paths if path.is_file()}
        report = checker.check(fixture_dir=self.fixtures)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["mode"], "fixed")
        self.assertEqual(report["changed_files"], [])
        self.assertEqual(len(report["files"]), 10)
        self.assert_all_patches_pass(report)
        order = [item["id"] for item in report["patches"]]
        self.assertLess(order.index("split_scan_recovery"), order.index("half_identity_status"))
        self.assertEqual({path: path.read_bytes() for path in before}, before)

    def test_default_fetches_ten_exact_pinned_blobs_using_read_only_transport(self):
        fetched = []

        def fetch(url):
            fetched.append(url)
            for entry in self.lock["files"]:
                suffix = entry["repository"] + "/contents/" + entry["path"] + "?ref=" + entry["revision"]
                if url == "https://api.github.com/repos/" + suffix:
                    return self.response(entry)
            self.fail("Unexpected source URL: " + url)

        with mock.patch.object(checker.runner, "fetch_json", side_effect=fetch):
            report = checker.check()
        self.assertEqual(len(fetched), 10)
        self.assertEqual(len(set(fetched)), 10)
        self.assertEqual(report["status"], "passed")
        self.assert_all_patches_pass(report)

    def test_candidate_comment_still_patches_but_cli_requires_review(self):
        with tempfile.TemporaryDirectory(prefix="sofle-candidate-test-") as temp:
            base = Path(temp)
            directory = base / "candidate"
            self.write_candidates(directory, changes={"layer_status.c": self.baseline["layer_status.c"] +
                                                       b"\n/* Candidate-only unrelated comment. */\n"})
            before = {path.name: path.read_bytes() for path in directory.iterdir()}
            result = self.cli("--candidate", DISPLAY + "=" + NEW_SHA,
                              "--candidate-fixture-dir", directory,
                              "--report", base / "report.json", "--markdown", base / "report.md")
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            report = json.loads((base / "report.json").read_text())
            self.assertEqual(report["status"], "needs_review")
            self.assertEqual(report["changed_files"], ["layer_status.c"])
            self.assert_all_patches_pass(report)
            self.assertIn("needs_review", (base / "report.md").read_text())
            self.assertEqual({path.name: path.read_bytes() for path in directory.iterdir()}, before)
            self.assertEqual({name: (self.fixtures / name).read_bytes() for name in self.baseline}, self.baseline)

    def test_new_revision_with_identical_targets_still_requires_review(self):
        fixed = next(item["revision"] for item in self.lock["files"] if item["project"] == DISPLAY)
        for revision, expected in ((NEW_SHA, "needs_review"), (fixed, "passed")):
            with self.subTest(revision=revision), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                self.write_candidates(directory, {DISPLAY: revision})
                report = checker.check(fixture_dir=self.fixtures, candidate_specs=[DISPLAY + "=" + revision],
                                       candidate_fixture_dir=directory)
                self.assertEqual(report["status"], expected)
                self.assertEqual(report["changed_files"], [])
                self.assert_all_patches_pass(report)

    def test_hash_and_context_drift_report_the_affected_patch_and_block_dependents(self):
        cases = [
            (DISPLAY, "custom_status_screen.c", self.baseline["custom_status_screen.c"] + b"\n",
             "oled_layout", None),
            ("zmk", "central.c", self.baseline["central.c"].replace(
                b"static int start_scanning(void);", b"static int start_scanning(int hint);", 1),
             "split_scan_recovery", "half_identity_status"),
        ]
        for project, name, source, failed, blocked in cases:
            with self.subTest(target=name), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                self.write_candidates(directory, {project: NEW_SHA}, {name: source})
                report = checker.check(fixture_dir=self.fixtures, candidate_specs=[project + "=" + NEW_SHA],
                                       candidate_fixture_dir=directory)
                self.assertEqual(report["status"], "needs_review")
                self.assertEqual(report["patch_application"], "failed")
                patches = {item["id"]: item for item in report["patches"]}
                self.assertEqual(patches[failed]["status"], "failed")
                self.assertEqual(patches[failed]["passes"][0]["failure"], "patch_rejected_source")
                self.assertEqual(patches["rpc_warnings"]["status"], "passed")
                if blocked:
                    self.assertEqual(patches[blocked]["status"], "blocked")
                    self.assertEqual(patches[blocked]["blocked_by"], [failed])
                self.assertEqual((directory / name).read_bytes(), source)

    def test_fixed_drift_missing_files_and_symlinks_fail_before_patching(self):
        for problem in ("drift", "missing", "symlink"):
            with self.subTest(problem=problem), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp) / "fixed"
                shutil.copytree(self.fixtures, directory)
                target = directory / "layer_status.c"
                if problem == "drift":
                    target.write_bytes(target.read_bytes() + b"\n")
                else:
                    target.unlink()
                    if problem == "symlink":
                        target.symlink_to(self.fixtures / "layer_status.c")
                with mock.patch.object(checker, "apply_patches") as apply:
                    with self.assertRaises(ValueError):
                        checker.check(fixture_dir=directory)
                    apply.assert_not_called()

    def test_candidate_arguments_reject_unknown_projects_tags_and_duplicates(self):
        invalid = [["unknown=" + NEW_SHA], [DISPLAY + "=main"], [DISPLAY + "=" + "f" * 39],
                   [DISPLAY + "=" + "g" * 40], ["../zmk=" + NEW_SHA], [DISPLAY],
                   [DISPLAY + "=" + NEW_SHA, DISPLAY + "=" + NEW_SHA]]
        for values in invalid:
            with self.subTest(values=values), self.assertRaises(ValueError):
                checker.parse_candidates(values, self.lock)
        self.assertEqual(checker.parse_candidates([DISPLAY + "=" + "A" * 40, "zmk=" + NEW_SHA], self.lock),
                         {DISPLAY: "a" * 40, "zmk": NEW_SHA})

    def test_offline_candidate_metadata_cannot_change_origin_or_escape_paths(self):
        changes = [("repository", "someone/else"), ("path", "../outside.c"),
                   ("revision", "c" * 40), ("size", -1), ("blob_sha", "bad")]
        for key, value in changes:
            with self.subTest(field=key), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                receipt = self.write_candidates(directory)
                entry = next(item for item in receipt["files"] if item["project"] == DISPLAY)
                entry[key] = value
                (directory / "candidate.json").write_text(json.dumps(receipt))
                with self.assertRaises(ValueError):
                    checker.candidate_files(directory, {DISPLAY: NEW_SHA}, self.lock, self.baseline, None)

    def test_candidate_missing_duplicate_wrong_revision_and_unselected_drift_fail_closed(self):
        for problem in ("missing", "duplicate", "revision", "unselected", "requires_candidate"):
            with self.subTest(problem=problem), tempfile.TemporaryDirectory() as temp:
                directory = Path(temp)
                changes = {"rgb_underglow.c": self.baseline["rgb_underglow.c"] + b"\n"} if problem == "unselected" else {}
                receipt = self.write_candidates(directory, changes=changes)
                if problem == "missing":
                    (directory / "settings_rpc_handler.c").unlink()
                elif problem == "duplicate":
                    receipt["files"][-1] = receipt["files"][0]
                elif problem == "revision":
                    receipt["candidates"][DISPLAY] = "d" * 40
                (directory / "candidate.json").write_text(json.dumps(receipt))
                with mock.patch.object(checker, "apply_patches") as apply:
                    with self.assertRaises(ValueError):
                        checker.check(fixture_dir=self.fixtures,
                                      candidate_specs=[] if problem == "requires_candidate" else [DISPLAY + "=" + NEW_SHA],
                                      candidate_fixture_dir=directory)
                    apply.assert_not_called()

    def test_online_candidate_uses_requested_commit_and_failed_transport_cannot_pass(self):
        fetched = []

        def fetch(url):
            fetched.append(url)
            for entry in self.lock["files"]:
                if entry["project"] == DISPLAY:
                    expected = ("https://api.github.com/repos/" + entry["repository"] + "/contents/" +
                                entry["path"] + "?ref=" + NEW_SHA)
                    if url == expected:
                        return self.response(entry)
            self.fail("Unexpected candidate URL: " + url)

        report = checker.check(fixture_dir=self.fixtures, candidate_specs=[DISPLAY + "=" + NEW_SHA], fetcher=fetch)
        self.assertEqual(len(fetched), 3)
        self.assertEqual(report["status"], "needs_review")
        self.assert_all_patches_pass(report)
        with self.assertRaises(OSError), mock.patch.object(checker, "apply_patches") as apply:
            checker.check(fixture_dir=self.fixtures, candidate_specs=[DISPLAY + "=" + NEW_SHA],
                          fetcher=mock.Mock(side_effect=OSError("network unavailable")))
        apply.assert_not_called()

    def test_candidate_transport_rejects_malformed_metadata_and_wrong_bytes(self):
        entry = self.lock["files"][0]
        for key, value in (("path", "other.c"), ("type", "symlink"), ("encoding", "none"),
                           ("sha", "0" * 40), ("size", 0), ("content", "not base64!?")):
            with self.subTest(field=key):
                response = self.response(entry)
                response[key] = value
                with self.assertRaises(ValueError):
                    checker.fetch_candidate(entry, NEW_SHA, lambda url: response)

    def test_index_requires_all_scripts_targets_safe_paths_and_cmake_order(self):
        index = checker.load_index(ROOT, self.lock)
        for problem in ("target", "order", "path", "script", "fixture_path"):
            with self.subTest(problem=problem), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                (root / "scripts").mkdir()
                shutil.copytree(ROOT / "zephyr", root / "zephyr")
                changed = copy.deepcopy(index)
                lock = copy.deepcopy(self.lock)
                if problem == "target":
                    changed["patches"][4]["targets"] = ["central.c"]
                elif problem == "order":
                    changed["patches"][0], changed["patches"][1] = changed["patches"][1], changed["patches"][0]
                    for number, item in enumerate(changed["patches"], 1):
                        item["order"] = number
                elif problem == "path":
                    changed["patches"][0]["args"] = ["../outside.c"]
                elif problem == "script":
                    (root / "zephyr/patch_unindexed.py").write_text("pass\n")
                else:
                    lock["files"][0]["path"] = "../outside.c"
                (root / "scripts/patch-manifest.json").write_text(json.dumps(changed))
                with self.assertRaises(ValueError):
                    checker.load_index(root, lock)

    def test_cli_errors_are_nonzero_with_reports_and_cannot_overwrite_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            report_path = Path(temp) / "error.json"
            result = self.cli("--candidate", "unknown=" + NEW_SHA, "--report", report_path)
            self.assertEqual(result.returncode, 2)
            report = json.loads(report_path.read_text())
            self.assertEqual(report["status"], "error")
            self.assertIn("no indexed patch targets", report["error"])
            for path in (self.fixtures / "layer_status.c", ROOT / "config/west.yml"):
                before = path.read_bytes()
                result = self.cli("--report", path)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(path.read_bytes(), before)
            result = self.cli("--report", report_path, "--markdown", report_path)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(json.loads(report_path.read_text()), report)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-dir", type=Path, required=True)
    args, remaining = parser.parse_known_args()
    UpstreamCheckTests.fixtures = args.fixture_dir.resolve()
    unittest.main(argv=[sys.argv[0], *remaining])

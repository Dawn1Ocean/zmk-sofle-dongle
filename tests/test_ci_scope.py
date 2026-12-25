"""Keep the other keyboard's branch out of Sofle builds and test PR merges."""

from copy import deepcopy
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("ci_scope", ROOT / "scripts/check_ci_scope.py")
scope = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scope)
BASE, HEAD, MERGE = "a" * 40, "b" * 40, "c" * 40
REPO = "example/keyboards"


class ScopeTests(unittest.TestCase):
    def setUp(self):
        self.env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_REF": "refs/pull/4/merge",
                    "GITHUB_SHA": MERGE, "GITHUB_REPOSITORY": REPO}
        self.payload = {"number": 4, "repository": {"full_name": REPO}, "pull_request": {
            "base": {"ref": scope.SOFLE_BASE, "sha": BASE, "repo": {"full_name": REPO}},
            "head": {"ref": "sofle/upgrade/core", "sha": HEAD}}}

    def validate(self, env=None, payload=None, checkout=MERGE, parents=None):
        return scope.validate_context(env or self.env, payload or self.payload, checkout,
                                      [BASE, HEAD] if parents is None else parents)

    def test_exact_merge_checkout_is_accepted(self):
        record = self.validate()
        self.assertEqual(record["base_sha"], BASE)
        self.assertEqual(record["head_sha"], HEAD)
        self.assertEqual(record["checkout_sha"], MERGE)

    def test_other_keyboard_pr_targets_are_rejected(self):
        for branch in ("cornix-v3.0.0-dongle", "migrate/dya-studio-sofle", "sofle/upgrade/other"):
            with self.subTest(branch=branch), self.assertRaises(ValueError):
                payload = deepcopy(self.payload)
                payload["pull_request"]["base"]["ref"] = branch
                self.validate(payload=payload)

    def test_pr_head_or_wrong_merge_is_rejected(self):
        for ref in ("refs/pull/4/head", "refs/pull/5/merge", "refs/heads/sofle/upgrade/core"):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                self.validate(env={**self.env, "GITHUB_REF": ref})
        for parents in ([BASE], [HEAD, BASE], ["d" * 40, HEAD], [BASE, "d" * 40]):
            with self.subTest(parents=parents), self.assertRaises(ValueError):
                self.validate(parents=parents)
        with self.assertRaises(ValueError):
            self.validate(checkout=HEAD)

    def branch_context(self, event, branch):
        ref = "refs/heads/" + branch
        return ({**self.env, "GITHUB_EVENT_NAME": event, "GITHUB_REF": ref},
                {"repository": {"full_name": REPO}, "ref": ref, "after": MERGE, "deleted": False})

    def test_push_and_dispatch_allow_only_cornix_branches(self):
        for event in ("push", "workflow_dispatch"):
            for branch in scope.PUSH_BRANCHES:
                with self.subTest(event=event, branch=branch):
                    env, payload = self.branch_context(event, branch)
                    self.assertEqual(self.validate(env, payload)["branch"], branch)
            for branch in ("cornix-v3.0.0-dongle", "migrate/dya-studio-sofle", "other", "sofle/"):
                with self.subTest(event=event, branch=branch), self.assertRaises(ValueError):
                    self.validate(*self.branch_context(event, branch))
        self.validate(*self.branch_context("workflow_dispatch", "sofle/upgrade/core"))
        with self.assertRaises(ValueError):
            self.validate(*self.branch_context("push", "sofle/upgrade/core"))

    def test_deleted_push_tags_and_stale_push_are_rejected(self):
        env, payload = self.branch_context("push", scope.SOFLE_BASE)
        for changes in ({"after": HEAD}, {"deleted": True}, {"ref": "refs/heads/cornix-v3.0.0-dongle"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.validate(env, {**payload, **changes})
        with self.assertRaises(ValueError):
            self.validate({**env, "GITHUB_REF": "refs/tags/cornix-release"}, payload)

    def test_missing_context_foreign_repository_and_target_event_are_rejected(self):
        for name in ("GITHUB_SHA", "GITHUB_EVENT_NAME", "GITHUB_REF", "GITHUB_REPOSITORY"):
            env = dict(self.env)
            del env[name]
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.validate(env=env)
        with self.assertRaises(ValueError):
            self.validate(env={**self.env, "GITHUB_EVENT_NAME": "pull_request_target"})
        payload = deepcopy(self.payload)
        payload["pull_request"]["base"]["repo"]["full_name"] = "example/other"
        with self.assertRaises(ValueError):
            self.validate(payload=payload)

    def test_raw_parents_survive_a_shallow_checkout(self):
        with tempfile.TemporaryDirectory(prefix="cornix-ci-scope-") as temp:
            root = Path(temp)
            def git(*args, input=None):
                return subprocess.check_output(["git", *args], cwd=root, text=True, input=input).strip()
            git("init", "--quiet")
            git("config", "user.name", "CI scope test")
            git("config", "user.email", "ci@example.invalid")
            tree = git("mktree", input="")
            base = git("commit-tree", tree, "-m", "base")
            head = git("commit-tree", tree, "-p", base, "-m", "head")
            merged = git("commit-tree", tree, "-p", base, "-p", head, "-m", "merge")
            git("update-ref", "HEAD", merged)
            (root / ".git/shallow").write_text(merged + "\n")
            self.assertEqual(scope.checkout_identity(root), (merged, [base, head]))


if __name__ == "__main__":
    unittest.main()

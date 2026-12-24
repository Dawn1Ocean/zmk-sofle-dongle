"""Verify the Cornix workflow's branch scope and the actual checked-out commit.

This is a CI mistake detector, not a repository permission or branch protection
mechanism. The other keyboard's main branch retains its own workflow unchanged.
"""

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

CORNIX_BASE = "cornix-v3.0.0-dongle"
PUSH_BRANCHES = {CORNIX_BASE, "fix/cornix-zephyr-4-1-peripheral-build"}


def require_sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}", value):
        raise ValueError("Expected a full Git commit SHA")
    return value


def checkout_identity(root):
    def git(*arguments):
        return subprocess.check_output(["git", *arguments], cwd=root, text=True).strip()

    sha = require_sha(git("rev-parse", "HEAD"))
    # Read the raw commit headers so parents remain visible in shallow checkouts.
    headers = git("cat-file", "-p", "HEAD").split("\n\n", 1)[0].splitlines()
    parents = [require_sha(line[7:]) for line in headers if line.startswith("parent ")]
    return sha, parents


def validate_context(environment, payload, checkout_sha, parent_shas):
    event = environment.get("GITHUB_EVENT_NAME")
    ref = environment.get("GITHUB_REF", "")
    sha = require_sha(environment.get("GITHUB_SHA"))
    repository = environment.get("GITHUB_REPOSITORY")
    if not isinstance(payload, dict) or not repository or payload.get("repository", {}).get("full_name") != repository:
        raise ValueError("Event repository must match the workflow repository")
    if require_sha(checkout_sha) != sha:
        raise ValueError("Checkout does not match the event's GITHUB_SHA")
    record = {"event": event, "ref": ref, "repository": repository,
              "event_sha": sha, "checkout_sha": checkout_sha, "parents": parent_shas}
    if event == "pull_request":
        number = payload.get("number")
        pull = payload.get("pull_request", {})
        base, head = pull.get("base", {}), pull.get("head", {})
        if type(number) is not int or number <= 0 or ref != f"refs/pull/{number}/merge":
            raise ValueError("PR checks require refs/pull/N/merge, not the PR head")
        if base.get("ref") != CORNIX_BASE or base.get("repo", {}).get("full_name") != repository:
            raise ValueError("PR must target this repository's Cornix maintenance branch")
        base_sha, head_sha = require_sha(base.get("sha")), require_sha(head.get("sha"))
        if parent_shas != [base_sha, head_sha]:
            raise ValueError("Checkout must merge the event's exact base and head commits")
        record.update(pr_number=number, base_ref=CORNIX_BASE, base_sha=base_sha,
                      head_ref=head.get("ref"), head_sha=head_sha)
    elif event in ("push", "workflow_dispatch"):
        if not ref.startswith("refs/heads/"):
            raise ValueError("Cornix builds require an allowed branch, not a tag")
        branch = ref.removeprefix("refs/heads/")
        allowed = branch in PUSH_BRANCHES or (
            event == "workflow_dispatch" and branch.startswith("cornix/") and len(branch) > len("cornix/"))
        if not allowed:
            raise ValueError("Branch is outside the Cornix workflow scope: " + branch)
        if event == "push" and (payload.get("ref") != ref or payload.get("after") != sha or payload.get("deleted") is not False):
            raise ValueError("Push payload must identify the checked-out live branch revision")
        record["branch"] = branch
    else:
        raise ValueError("Unsupported Cornix build event: " + str(event))
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = {"status": "failed"}
    try:
        event_path = os.environ.get("GITHUB_EVENT_PATH")
        if not event_path:
            raise ValueError("GITHUB_EVENT_PATH is required")
        payload = json.loads(Path(event_path).read_text())
        sha, parents = checkout_identity(Path.cwd())
        report.update(validate_context(os.environ, payload, sha, parents))
        report["status"] = "passed"
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
        print(report["error"], file=sys.stderr)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print("Cornix CI scope: " + report["status"])
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())

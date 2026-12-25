"""Run the firmware host tests against reviewed, byte-exact upstream fixtures.

CI fetches fixtures from config/west.yml's pinned commits. Offline runs may pass
--fixture-dir DIR containing the ten files and a fixtures.json identical to
scripts/regression-fixtures.json; source bytes are still verified independently.
Install scripts/requirements-ci.txt before running this script.
"""

import argparse
import base64
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import quote, urlparse
from urllib.request import Request, urlopen

import yaml

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_TESTS = {
    "test_display_pause.py": ("--core-source", "display_main.c"),
    "test_oled_shift.py": ("--screen-source", "custom_status_screen.c"),
    "test_rgbled_spi_pm.py": ("rgb_widget.c", "battery.c"),
    "test_rgbled_battery.py": ("rgb_widget.c", "battery.c"),
    "test_half_status_recovery.py": ("--central-source", "central.c"),
    "test_half_status_peripheral.py": (),
    "test_battery_initial_sample.py": ("--battery-source", "battery.c"),
    "test_patch_compatibility.py": ("--fixture-dir", "."),
    "test_check_upstream.py": ("--fixture-dir", "."),
}


def git_blob_sha(data):
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


def validate_lock(root, lock):
    manifest = yaml.safe_load((root / "config/west.yml").read_text())["manifest"]
    projects = {project["name"]: project for project in manifest["projects"]}
    remotes = {remote["name"]: remote["url-base"] for remote in manifest["remotes"]}
    if lock.get("version") != 1 or len(lock.get("files", [])) != 10:
        raise ValueError("Expected regression fixture manifest version 1 with ten sources")
    names = set()
    for entry in lock["files"]:
        if Path(entry["name"]).name != entry["name"] or entry["name"] in names:
            raise ValueError("Fixture filenames must be unique basenames")
        names.add(entry["name"])
        project = projects[entry["project"]]
        revision = project["revision"]
        if not re.fullmatch(r"[0-9a-f]{40}", revision) or revision != entry["revision"]:
            raise ValueError(f"Review and update fixture lock for {entry['project']} revision")
        url = project.get("url") or (
            remotes[project["remote"]].rstrip("/") + "/" + project.get("repo-path", project["name"])
        )
        parsed = urlparse(url)
        repository = parsed.path.strip("/").removesuffix(".git")
        if parsed.scheme != "https" or parsed.netloc != "github.com" or repository != entry["repository"]:
            raise ValueError(f"Fixture repository differs from west.yml: {entry['project']}")
        if not re.fullmatch(r"[0-9a-f]{40}", entry["blob_sha"]) or entry["size"] <= 0:
            raise ValueError("Invalid fixture blob metadata")
    if names != {"display_main.c", "battery.c", "central.c", "rgb_widget.c", "custom_status_screen.c",
                 "layer_status.c", "battery_status.c", "event_manager.h", "studio_custom.h",
                 "settings_rpc_handler.c"}:
        raise ValueError("Unexpected regression fixture filenames")


def verify_bytes(data, entry):
    if len(data) != entry["size"] or git_blob_sha(data) != entry["blob_sha"]:
        raise ValueError(f"Fixture bytes do not match the reviewed Git blob: {entry['name']}")


def verify_fixture_dir(directory, lock):
    receipt = json.loads((directory / "fixtures.json").read_text())
    if receipt != lock:
        raise ValueError("Offline fixtures.json differs from the reviewed fixture lock")
    for entry in lock["files"]:
        verify_bytes((directory / entry["name"]).read_bytes(), entry)


def fetch_json(url):
    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "cornix-firmware-regression",
    }
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    with urlopen(Request(url, headers=headers), timeout=30) as response:
        return json.load(response)


def download_fixtures(directory, lock):
    for entry in lock["files"]:
        url = ("https://api.github.com/repos/" + entry["repository"] + "/contents/" +
               quote(entry["path"], safe="/") + "?ref=" + entry["revision"])
        result = fetch_json(url)
        if (result.get("type") != "file" or result.get("path") != entry["path"] or
                result.get("sha") != entry["blob_sha"] or result.get("size") != entry["size"] or
                result.get("encoding") != "base64"):
            raise ValueError(f"GitHub fixture metadata differs from reviewed source: {entry['name']}")
        data = base64.b64decode("".join(result["content"].split()), validate=True)
        verify_bytes(data, entry)
        (directory / entry["name"]).write_bytes(data)
    (directory / "fixtures.json").write_text(json.dumps(lock, indent=2) + "\n")
    verify_fixture_dir(directory, lock)


def python_suites(root, fixtures):
    tests = root / "tests"
    found = {path.name for path in tests.glob("test_*.py")}
    missing = set(FIXTURE_TESTS) - found
    if missing:
        raise ValueError("Required regression tests missing: " + ", ".join(sorted(missing)))
    suites = []
    for name in sorted(found):
        arguments = [arg if arg.startswith("--") else str(fixtures / arg)
                     for arg in FIXTURE_TESTS.get(name, ())]
        suites.append((name, [sys.executable, str(tests / name), *arguments]))
    return suites


def run_suite(name, command, report, root):
    print(f"Running {name}", flush=True)
    result = subprocess.run(command, cwd=root)
    report["suites"].append({"name": name, "command": command, "returncode": result.returncode})
    if result.returncode:
        raise RuntimeError(f"{name} failed with exit code {result.returncode}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-dir", type=Path, help="Explicit offline fixtures with verified metadata")
    parser.add_argument("--report", type=Path, help="Write JSON results, including on failure")
    args = parser.parse_args()
    report = {"status": "running", "fixtures": {}, "suites": []}
    try:
        lock = json.loads((ROOT / "scripts/regression-fixtures.json").read_text())
        report["fixtures"] = {"mode": "offline" if args.fixture_dir else "github",
                              "verified": False, "manifest": lock}
        validate_lock(ROOT, lock)
        compiler = shutil.which("cc")
        if not compiler:
            raise RuntimeError("A host C compiler (cc) is required")
        with ExitStack() as stack:
            build_dir = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="cornix-tests-")))
            if args.fixture_dir:
                fixtures = args.fixture_dir.resolve()
                verify_fixture_dir(fixtures, lock)
            else:
                fixtures = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="cornix-fixtures-")))
                download_fixtures(fixtures, lock)
            report["fixtures"]["verified"] = True
            suites = python_suites(ROOT, fixtures)
            binary = build_dir / "cornix_half_state"
            run_suite("compile_half_state", [compiler, "-std=c11", "-Wall", "-Wextra", "-Werror",
                      "-I", str(ROOT / "zephyr/include"), str(ROOT / "zephyr/cornix_half_state.c"),
                      str(ROOT / "tests/cornix_half_state.c"), "-o", str(binary)], report, ROOT)
            run_suite("cornix_half_state", [str(binary)], report, ROOT)
            for name, command in suites:
                run_suite(name, command, report, ROOT)
        report["status"] = "passed"
    except Exception as error:
        report["status"] = "failed"
        report["error"] = f"{type(error).__name__}: {error}"
        print(report["error"], file=sys.stderr)
    finally:
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(f"Regression checks: {report['status']} ({len(report['suites'])} commands)")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())

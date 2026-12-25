"""Check Cornix patches on fixed or candidate upstream files without changing them.

The default checks all ten reviewed files and applies all eight local patches
twice inside a temporary west-shaped workspace. Candidate checks only inspect
the indexed files; a new dependency revision always needs human review and a
full firmware build, even if its patch targets are unchanged.

Offline candidates use --candidate-fixture-dir DIR with ten files and a
candidate.json shaped as {"version": 1, "candidates": {PROJECT: SHA}, "files":
[...the same metadata fields as regression-fixtures.json, for candidate bytes]}.
Unselected projects must exactly retain the fixed fixture metadata and bytes.
"""

import argparse
import base64
from contextlib import ExitStack
import importlib.util
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import tempfile
from urllib.parse import quote

ROOT = Path(__file__).resolve().parents[1]
# Reading the helper must not add bytecode files to the source checkout.
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("cornix_regression_helpers", ROOT / "scripts/run_regression.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def safe_relative(value):
    if not isinstance(value, str) or "\\" in value:
        raise ValueError("Expected a POSIX relative path")
    path = PurePosixPath(value)
    if not value or path.is_absolute() or any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("Unsafe relative path: " + value)
    return path


def load_index(root, lock):
    index = json.loads((root / "scripts/patch-manifest.json").read_text())
    patches = index.get("patches", [])
    if index.get("version") != 1 or len(patches) != 8 or len(lock["files"]) != 10:
        raise ValueError("Expected the reviewed eight-patch, ten-file index")
    files = {entry["name"]: entry for entry in lock["files"]}
    if len(files) != 10:
        raise ValueError("Fixture names must be unique")
    paths = set()
    for entry in files.values():
        project = safe_relative(entry["project"])
        if len(project.parts) != 1:
            raise ValueError("Project names must be single path components")
        path = str(project / safe_relative(entry["path"]))
        if path in paths:
            raise ValueError("Duplicate upstream target path")
        paths.add(path)
    if [item.get("order") for item in patches] != list(range(1, 9)):
        raise ValueError("Patch index must list unique consecutive application order")
    expected_scripts = {str(path.relative_to(root)) for path in (root / "zephyr").glob("patch_*.py")}
    actual_scripts = {item.get("script") for item in patches}
    if actual_scripts != expected_scripts or len(actual_scripts) != len(patches):
        raise ValueError("Patch index must cover every local patch script exactly once")
    cmake = (root / "zephyr/CMakeLists.txt").read_text()
    positions, covered, seen = [], set(), set()
    for item in patches:
        identifier = item.get("id")
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-z][a-z0-9_]*", identifier) or identifier in seen:
            raise ValueError("Patch IDs must be unique")
        script = safe_relative(item["script"])
        script_path = root / script
        if not script_path.is_file() or script_path.is_symlink():
            raise ValueError("Missing regular patch script: " + str(script))
        for key in ("purpose", "guards", "remove_when"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError("Patch index needs " + key + ": " + identifier)
        targets = item.get("targets", [])
        if not targets or len(set(targets)) != len(targets) or not set(targets) <= files.keys():
            raise ValueError("Unknown or duplicate patch target: " + identifier)
        covered.update(targets)
        if not item.get("args"):
            raise ValueError("Patch arguments are required: " + identifier)
        for argument in item["args"]:
            safe_relative(argument)
        if not set(item.get("depends_on", [])) <= seen:
            raise ValueError("Patch prerequisites must appear earlier: " + identifier)
        seen.add(identifier)
        token = '"${CMAKE_CURRENT_LIST_DIR}/' + script.name + '"'
        if cmake.count(token) != 1:
            raise ValueError("Patch must be invoked once by CMake: " + identifier)
        positions.append(cmake.index(token))
    if covered != files.keys() or positions != sorted(positions):
        raise ValueError("Patch targets/order must cover all fixtures and match CMake")
    return index


def parse_candidates(values, lock):
    supported = {entry["project"] for entry in lock["files"]}
    result = {}
    for value in values:
        if "=" not in value:
            raise ValueError("Use --candidate PROJECT=40_HEX_COMMIT")
        project, revision = value.split("=", 1)
        if project not in supported:
            raise ValueError("Candidate project has no indexed patch targets: " + project)
        if project in result or not re.fullmatch(r"[0-9a-fA-F]{40}", revision):
            raise ValueError("Candidate projects must be unique and use full commit SHAs")
        result[project] = revision.lower()
    return result


def file_record(data, entry):
    return {**entry, "blob_sha": runner.git_blob_sha(data), "size": len(data)}


def fetch_candidate(entry, revision, fetcher):
    url = ("https://api.github.com/repos/" + entry["repository"] + "/contents/" +
           quote(entry["path"], safe="/") + "?ref=" + revision)
    result = fetcher(url)
    if (not isinstance(result, dict) or result.get("type") != "file" or
            result.get("path") != entry["path"] or result.get("encoding") != "base64" or
            type(result.get("size")) is not int or result["size"] < 0 or
            not re.fullmatch(r"[0-9a-f]{40}", str(result.get("sha", "")))):
        raise ValueError("Unexpected candidate metadata: " + entry["name"])
    data = base64.b64decode("".join(result["content"].split()), validate=True)
    actual = file_record(data, {**entry, "revision": revision})
    if actual["size"] != result["size"] or actual["blob_sha"] != result["sha"]:
        raise ValueError("Candidate bytes differ from reported Git blob: " + entry["name"])
    return data, actual


def candidate_files(directory, candidates, lock, baseline, fetcher):
    entries = {entry["name"]: entry for entry in lock["files"]}
    data, records = {}, {}
    if directory:
        receipt = json.loads((directory / "candidate.json").read_text())
        listed = receipt.get("files", [])
        if (receipt.get("version") != 1 or receipt.get("candidates") != candidates or
                not isinstance(listed, list) or len(listed) != len(entries)):
            raise ValueError("Offline candidate manifest does not match the requested revisions")
        records = {item["name"]: item for item in listed}
        if records.keys() != entries.keys() or len(records) != len(listed):
            raise ValueError("Offline candidates must contain every indexed file exactly once")
    for name, entry in entries.items():
        revision = candidates.get(entry["project"], entry["revision"])
        if directory:
            item = records[name]
            expected = {**entry, "revision": revision}
            for key in ("name", "project", "repository", "revision", "path"):
                if item.get(key) != expected[key]:
                    raise ValueError("Offline candidate source metadata differs: " + name)
            if (type(item.get("size")) is not int or item["size"] < 0 or
                    not re.fullmatch(r"[0-9a-f]{40}", str(item.get("blob_sha", "")))):
                raise ValueError("Invalid offline candidate blob metadata: " + name)
            path = directory / name
            if path.is_symlink() or not path.is_file():
                raise ValueError("Missing regular candidate file: " + name)
            raw = path.read_bytes()
            runner.verify_bytes(raw, item)
            if revision == entry["revision"] and item != entry:
                raise ValueError("Unchanged revisions must retain exact fixed metadata: " + name)
            data[name] = raw
        elif revision == entry["revision"]:
            data[name], records[name] = baseline[name], entry
        else:
            data[name], records[name] = fetch_candidate(entry, revision, fetcher)
        if revision == entry["revision"] and data[name] != baseline[name]:
            raise ValueError("Unchanged revisions must retain fixed bytes: " + name)
    return data, records


def workspace_snapshot(directory):
    return {str(path.relative_to(directory)): path.read_bytes()
            for path in directory.rglob("*") if path.is_file()}


def restore_snapshot(directory, original):
    for path in directory.rglob("*"):
        if path.is_file() and str(path.relative_to(directory)) not in original:
            path.unlink()
    for relative, data in original.items():
        path = directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def apply_patches(root, lock, index, sources):
    entries = {entry["name"]: entry for entry in lock["files"]}
    paths = {name: str(PurePosixPath(entry["project"]) / entry["path"])
             for name, entry in entries.items()}
    results = {item["id"]: {"id": item["id"], "script": item["script"],
               "targets": item["targets"], "status": "pending", "passes": [], "idempotent": False}
               for item in index["patches"]}
    with tempfile.TemporaryDirectory(prefix="cornix-upstream-") as temp:
        workspace = Path(temp)
        for name, relative in paths.items():
            path = workspace / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(sources[name])
        for pass_number in (1, 2):
            for item in index["patches"]:
                record = results[item["id"]]
                blockers = [identifier for identifier in item.get("depends_on", [])
                            if results[identifier]["status"] != "passed"]
                if blockers:
                    record.update(status="blocked", blocked_by=blockers)
                    continue
                if pass_number == 2 and record["status"] != "passed":
                    continue
                before = workspace_snapshot(workspace)
                command = [sys.executable, "-B", str(root / item["script"])]
                for argument in item["args"]:
                    path = workspace / safe_relative(argument)
                    if not path.exists():
                        raise ValueError("Missing patch argument path: " + argument)
                    command.append(str(path))
                process = subprocess.run(command, cwd=workspace, capture_output=True, text=True, timeout=30)
                after = workspace_snapshot(workspace)
                changed = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
                allowed = {paths[name] for name in item["targets"]}
                failure = None
                if process.returncode:
                    failure = "patch_rejected_source"
                elif not changed <= allowed:
                    failure = "patch_modified_unlisted_files"
                elif pass_number == 2 and changed:
                    failure = "patch_not_idempotent"
                record["passes"].append({"pass": pass_number, "returncode": process.returncode,
                                          "stdout": process.stdout, "stderr": process.stderr,
                                          "changed_files": sorted(changed), "failure": failure})
                record["status"] = "failed" if failure else "passed"
                if failure:
                    restore_snapshot(workspace, before)
                elif pass_number == 2:
                    record["idempotent"] = True
    return list(results.values())


def check(root=ROOT, fixture_dir=None, candidate_specs=(), candidate_fixture_dir=None, fetcher=None):
    root = Path(root).resolve()
    lock = json.loads((root / "scripts/regression-fixtures.json").read_text())
    runner.validate_lock(root, lock)
    index = load_index(root, lock)
    candidates = parse_candidates(candidate_specs, lock)
    if candidate_fixture_dir and not candidates:
        raise ValueError("--candidate-fixture-dir requires --candidate")
    with ExitStack() as stack:
        if fixture_dir:
            directory = Path(fixture_dir).resolve()
            for entry in lock["files"]:
                path = directory / entry["name"]
                if not path.is_file() or path.is_symlink():
                    raise ValueError("Missing regular fixed fixture: " + entry["name"])
            runner.verify_fixture_dir(directory, lock)
        else:
            directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="cornix-fixed-")))
            runner.download_fixtures(directory, lock)
        baseline = {entry["name"]: (directory / entry["name"]).read_bytes() for entry in lock["files"]}
        sources, records = candidate_files(Path(candidate_fixture_dir).resolve() if candidate_fixture_dir else None,
                                           candidates, lock, baseline, fetcher or runner.fetch_json)
        changed = [entry["name"] for entry in lock["files"] if sources[entry["name"]] != baseline[entry["name"]]]
        revisions = {entry["project"]: entry["revision"] for entry in lock["files"]}
        revision_changes = {project: {"from": revisions[project], "to": revision}
                            for project, revision in candidates.items() if revision != revisions[project]}
        patches = apply_patches(root, lock, index, sources)
    compatible = all(item["status"] == "passed" and item["idempotent"] for item in patches)
    review = bool(changed or revision_changes)
    status = "needs_review" if review else "passed" if compatible else "failed"
    return {"version": 1, "status": status, "mode": "candidate" if candidates else "fixed",
            "scope": "Indexed patch targets only; not an upstream release compatibility or hardware test",
            "candidates": candidates, "revision_changes": revision_changes, "changed_files": changed,
            "patch_application": "passed" if compatible else "failed", "patches": patches,
            "fixed_fixtures_verified": True, "sources_unchanged": True,
            "files": [{"name": entry["name"], "project": entry["project"], "path": entry["path"],
                       "fixed_revision": entry["revision"], "candidate_revision": records[entry["name"]]["revision"],
                       "fixed_blob": entry["blob_sha"], "candidate_blob": records[entry["name"]]["blob_sha"],
                       "changed": entry["name"] in changed} for entry in lock["files"]]}


def markdown(report):
    lines = ["# Cornix upstream patch preflight", "", "Status: **" + report["status"] + "**", ""]
    if "error" in report:
        return "\n".join(lines + [report["error"], ""])
    lines += [report["scope"], "", "| Project | Fixed commit | Candidate commit |",
              "| --- | --- | --- |"]
    for project, change in report["revision_changes"].items():
        lines.append(f"| {project} | `{change['from']}` | `{change['to']}` |")
    if not report["revision_changes"]:
        lines.append("| No revision change | — | — |")
    lines += ["", "Changed files: " + (", ".join(report["changed_files"]) or "none"), "",
              "| Patch | Result | Idempotent |", "| --- | --- | --- |"]
    for item in report["patches"]:
        lines.append(f"| {item['id']} | {item['status']} | {item['idempotent']} |")
    for item in report["patches"]:
        if item["status"] != "passed":
            detail = next((trial["stderr"].strip() for trial in item["passes"] if trial["failure"]), "")
            if detail:
                lines.append("\n### " + item["id"] + "\n\n```text\n" +
                             detail.replace("```", "'''") + "\n```\n")
            elif item.get("blocked_by"):
                lines.append("\n" + item["id"] + " blocked by: " + ", ".join(item["blocked_by"]) + "\n")
    lines += ["", "This check never updates west.yml, fixture locks or patch hashes.",
              "Changed candidates require review and the full firmware CI before adoption.", ""]
    return "\n".join(lines)


def validate_outputs(paths, fixture_directories):
    """Reports may live in the checkout, but never overwrite its inputs."""
    protected = [ROOT / name for name in
                 ("zephyr", "scripts", "config", "tests", ".github", "docs", "patches")]
    protected += [Path(path).resolve() for path in fixture_directories if path]
    reserved = {ROOT / name for name in ("build.yaml", "README.md", "AGENTS.md", "LICENSE")}
    used = set()
    for value in paths:
        if not value:
            continue
        path = value.resolve()
        if path in used or path in reserved or any(path == base or base in path.parents for base in protected):
            raise ValueError("Report path would overwrite a source/input or another report: " + str(value))
        used.add(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture-dir", type=Path, help="Verified offline fixed fixtures")
    parser.add_argument("--candidate", action="append", default=[], metavar="PROJECT=SHA")
    parser.add_argument("--candidate-fixture-dir", type=Path, help="Offline candidate files with candidate.json")
    parser.add_argument("--report", type=Path, help="Write JSON, including failures")
    parser.add_argument("--markdown", type=Path, help="Write a readable review summary")
    args = parser.parse_args()
    try:
        validate_outputs((args.report, args.markdown), (args.fixture_dir, args.candidate_fixture_dir))
    except ValueError as error:
        print("Cornix upstream preflight: error\n" + str(error), file=sys.stderr)
        return 2
    try:
        report = check(fixture_dir=args.fixture_dir, candidate_specs=args.candidate,
                       candidate_fixture_dir=args.candidate_fixture_dir)
    except Exception as error:
        report = {"version": 1, "status": "error", "error": type(error).__name__ + ": " + str(error)}
    for path, content in ((args.report, json.dumps(report, indent=2) + "\n"),
                          (args.markdown, markdown(report))):
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
    print("Cornix upstream preflight: " + report["status"])
    if report.get("error"):
        print(report["error"], file=sys.stderr)
    return 0 if report["status"] == "passed" else 2 if report["status"] == "error" else 1


if __name__ == "__main__":
    sys.exit(main())

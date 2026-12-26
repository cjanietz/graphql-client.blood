"""Build the Profile test host outside the five distributed packages."""

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, check_and_lint, rejected, require, test_suite
from reference import PROFILE, expected, read_json, sha256
from workspace import copy_workspace

CASES = ("sdl-indexed", "sdl-constructed", "snapshot-indexed", "snapshot-constructed")


def stage(dest):
    copy_workspace(dest)
    shutil.copytree(ROOT / ".blood/pkgs", dest / ".blood/pkgs")
    shutil.copytree(ROOT / "tests/integration", dest / "pkg/profile_checks")
    for folder in ("schema", "operations"):
        shutil.copytree(PROFILE / folder, dest / "profile" / folder)
    snapshot = read_json(PROFILE / "schema/introspection.json")
    snapshot["data"]["__schema"]["types"][0]["fields"] = None
    (dest / "profile/null-fields.json").write_text(json.dumps(snapshot))
    (dest / "observed").mkdir()


def compare_request(case, actual, reference, digest):
    require(isinstance(actual, dict) and actual.keys() == reference.keys(), f"{case}: request keys differ")
    for field in ("operationName", "query", "variables"):
        require(actual[field] == reference[field], f"{case}: {field} differs")
    require(type(actual["variables"]["first"]) is int, f"{case}: first must be an integer")
    require(sha256(actual["query"]) == digest, f"{case}: query digest differs")


def handoff(dest):
    """Only copy the observed bytes after every comparison has succeeded."""
    output = dest / "request.json"
    require(not output.exists(), "Profile: stale handoff in build directory")
    reference, digest, _ = expected(PROFILE / "expected")
    for case in CASES:
        actual = read_json(dest / "observed" / f"{case}.json")
        compare_request(case, actual, reference, digest)
    controls = {
        "reversed": reference,
        "quoted": dict(reference, variables={"id": 'a"b', "first": 3}),
        "page": dict(reference, variables={"id": "42", "first": 7}),
        "alias": dict(reference, query=reference["query"].replace("label:", "display:")),
    }
    files = {f"{case}.json" for case in (*CASES, *controls)}
    require({p.name for p in (dest / "observed").iterdir()} == files,
            "Profile: unexpected or missing request output")
    for case, control in controls.items():
        actual = read_json(dest / "observed" / f"{case}.json")
        compare_request(case, actual, control, sha256(control["query"]))
        require((sha256(actual["query"]) != digest) == (case == "alias"),
                f"{case}: unexpected change in document identity")
    shutil.copyfile(dest / "observed/sdl-indexed.json", output)
    return output


def verify_profile(dest, mode):
    stage(dest)
    check_and_lint(dest, "Profile")
    tests = test_suite(dest, "Profile", mode, "profile_checks.")
    require(len(tests) >= 16, f"Profile {mode}: missing required integration tests")
    request = handoff(dest)
    with rejected("stale handoff"):
        handoff(dest)
    failed = dest / "failed"
    shutil.copytree(dest / "observed", failed / "observed")
    last = failed / "observed/snapshot-constructed.json"
    changed = read_json(last)
    changed["query"] += "\n"
    last.write_text(json.dumps(changed))
    with rejected("snapshot-constructed: query differs"):
        handoff(failed)
    require(not (failed / "request.json").exists(), "Failed run emitted a request")
    print(f"  {', '.join(CASES)}: verified 111 bytes, variables and digest")
    return request


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        for mode in ("debug", "release"):
            verify_profile(Path(temp) / mode, mode)

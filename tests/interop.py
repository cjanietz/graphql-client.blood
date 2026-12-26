"""Install the published server outside the client dependency graph."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import (ROOT, SERVER_GRAPHQL, cache_packages, fetch_locked, offline_lock,
                    rejected, require, run, test_suite)
from profile import compare_request, verify_profile
from reference import PROFILE, expected, read_json

SERVER = "b80c201eda2c75e2100c08a3eb8c5e5684352728"
CACHE = ROOT / ".blood/server/pkgs"


def stage_server(dest, fetch=False):
    dest.mkdir(parents=True)
    for src in (ROOT / "tests/server").iterdir():
        if src.suffix in (".blood", ".lock"):
            shutil.copyfile(src, dest / src.name)
    packages = dest / ".blood/pkgs"
    if fetch or not CACHE.is_dir():
        fetch_locked(dest, "isolated server")
    else:
        shutil.copytree(CACHE, packages)
    deps = offline_lock(dest)
    pins = sorted((d["name"], d["rev"]) for d in deps)
    require(pins == [("graphql", SERVER_GRAPHQL), ("graphql_server", SERVER)],
            "Server: unexpected dependency pins")
    require((dest / "package.lock").read_bytes() == (ROOT / "tests/server/package.lock").read_bytes(),
            "Server: dependency acquisition changed the lockfile")
    if fetch:
        cache_packages(dest, CACHE)


def deliver(observed, dest, request, digest, label="Server"):
    require(observed.is_file() and not observed.is_symlink(), f"{label}: missing observed request")
    require(not (dest / "request.json").exists(), f"{label}: stale request")
    payload = observed.read_bytes()
    compare_request(f"{label} server input", json.loads(payload), request, digest)
    (dest / "request.json").write_bytes(payload)


def verify_server(dest, mode, observed, name="Server"):
    label = f"{name} {mode}"
    require(not dest.exists(), f"{label}: stale server directory")
    stage_server(dest)
    request, digest, response = expected(PROFILE / "expected")
    with TemporaryDirectory() as temp:
        bad = Path(temp) / "tampered.json"
        with rejected(f"{label}: missing observed request"):
            deliver(bad, dest, request, digest, label)
        for field, value in (("query", request["query"] + "\n"), ("operationName", "Other"),
                             ("variables", {"id": "42", "first": 4})):
            bad.write_text(json.dumps({**request, field: value}))
            with rejected(f"{label} server input: {field} differs"):
                deliver(bad, dest, request, digest, label)
    deliver(observed, dest, request, digest, label)
    with rejected(f"{label}: stale request"):
        deliver(observed, dest, request, digest, label)
    for filename in ("root.graphqls", "posts.graphqls"):
        shutil.copyfile(PROFILE / "schema" / filename, dest / filename)
    require({p.name for p in dest.glob("*.json")} == {"request.json"} and
            not (dest / "expected").exists() and not (dest / "digest.txt").exists(),
            f"{label}: unexpected reference input or stale output")
    run(dest, "blood", "check")
    test_suite(dest, name, mode, "profile_server.execute observed Profile")
    require((dest / "digest.txt").read_text() == digest, f"{label}: query digest differs")
    arguments = read_json(dest / "arguments.json")
    require(arguments == request["variables"] and type(arguments["first"]) is int,
            f"{label}: resolver arguments differ")
    require(read_json(dest / "response.json") == response, f"{label}: response differs")
    print("  Observed request, server digest, resolver arguments and response agree")
    return dest / "response.json"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="populate the isolated server cache")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        work = Path(temp)
        if args.fetch:
            stage_server(work / "server", fetch=True)
            print("Isolated server: locked dependencies fetched")
        else:
            for mode in ("debug", "release"):
                request_file = verify_profile(work / mode / "profile", mode)
                verify_server(work / mode / "server", mode, request_file)

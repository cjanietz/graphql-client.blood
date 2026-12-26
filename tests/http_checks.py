"""Run the optional HTTP adapter and both generated Profile callers without a listener."""

import json
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional

from checks import (HTTP_HASHES, ROOT, CheckError, blood_json, check_and_lint, check_http_dep, offline_lock,
                    require, required_suite, run)
from example_generation import generate_examples, install_examples
from profile import compare_request
from reference import PROFILE, expected
from runtime_checks import CONSUMERS, HOST
from workspace import WORKSPACE_FILES, copy_workspace

CLIENT = ROOT / "tests/http_client"
BINDINGS = {"reference": {"id": "42", "first": 3}, "escaped": {"id": 'a"b\\λ', "first": 5},
            "page": {"id": "42", "first": 7}}


@dataclass(frozen=True)
class Evidence:
    token: str
    client: Path
    server: Optional[Path] = None


def stage_client(dest, name, mode, generated, live=False):
    """Give each producer its own app, with no server, CLI or generator in the graph."""
    label = f"HTTP {name} {mode}"
    require(name in CONSUMERS and not dest.exists(), f"{label}: unknown or stale application")
    members = ["pkg/runtime", "pkg/http"]
    if name == "projection":
        members.append("pkg/dsl")
    files = [p for p in WORKSPACE_FILES if str(Path(p).parent) in members and not p.endswith("_tests.blood")]
    copy_workspace(dest, files)
    shutil.copytree(ROOT / ".blood/pkgs", dest / ".blood/pkgs")
    grants = (ROOT / "workspace.blood").read_text().split("grants:", 1)[1]
    (dest / "workspace.blood").write_text(
        "Workspace {\n    members: " + json.dumps([*members, "sample"]) + "\n    grants:" + grants)
    app = dest / "sample"
    app.mkdir()
    manifest = (CLIENT / "package.blood").read_text()
    if name == "projection":
        manifest = manifest.replace("deps: [", 'deps: [\n        Dep { name: "graphql_client_dsl", caps: [] }')
    if live:
        manifest = manifest.replace("test_caps: [.Fs]", 'entry: "sample.main"')
    (app / "package.blood").write_text(manifest)
    for src in (HOST / name / "cases.blood", CLIENT / f"{name}.blood", CLIENT / "common.blood",
                CLIENT / ("live.blood" if live else "offline_tests.blood")):
        shutil.copyfile(src, app / src.name)
    if not live:
        shutil.copyfile(ROOT / "examples" / f"{name}.blood.example", app / "producer.blood")
    install_examples(app, mode, ("shop",) if name == "named" else ("catalog",), generated)
    run(dest, "blood", "pkg", "lock", "--offline")
    deps = offline_lock(dest)
    require({d["name"] for d in deps} == set(HTTP_HASHES) | ({"graphql"} if name == "projection" else set()),
            f"{label}: unexpected dependency graph")
    for package in deps:
        if package["name"] != "graphql":
            check_http_dep(package, label)
    info = blood_json(dest, "pkg", "info", "sample")
    direct = {"graphql_client", "graphql_client_http", "http"}
    if name == "projection":
        direct.add("graphql_client_dsl")
    require(set(info["deps"]) == direct and not info["allow_ffi"], f"{label}: wrong dependencies or FFI")
    check_and_lint(dest, label)
    return app


def read_evidence(path, token, label):
    require(path.is_file() and not path.is_symlink(), f"{label}: missing observation")
    try:
        actual = json.loads(path.read_bytes())
    except (OSError, ValueError) as error:
        raise CheckError(f"{label}: unreadable observation") from error
    require(isinstance(actual, dict) and actual.get("run") == token, f"{label}: stale observation")
    return actual


def check_profile(actual, label, case="reference"):
    request, digest, response = expected(PROFILE / "expected")
    reference = dict(request, variables=BINDINGS["escaped" if case == "extended" else case])
    if case == "extended":
        reference["extensions"] = {"trace": {"values": [" +%&=雪", None]}}
        require(actual.get("request", {}).get("extensions") == reference["extensions"],
                f"{label}: extensions differ")
    compare_request(label, actual.get("request"), reference, digest)
    require(actual.get("result") == response, f"{label}: typed result differs")


def verify_offline(dest, name, mode, generated):
    stage_client(dest, name, mode, generated)
    label = f"HTTP offline {name}"
    exchange = dest / "exchange"
    exchange.mkdir()
    stages = [f"{via}-{case}" for via in ("recording", "stub") for case in BINDINGS] + ["stub-extended"]
    runs = {stage: secrets.token_hex(16) for stage in stages}
    for stage, token in runs.items():
        (exchange / f"{stage}.id").write_text(token)
    required_suite(dest, label, mode, "sample.HTTP consumer ", 5)
    for stage, token in runs.items():
        context = f"{label} {mode} {stage}"
        path = exchange / f"{stage}.json"
        check_profile(read_evidence(path, token, context), context, stage.split("-")[1])
    require({p.stem for p in exchange.glob("*.json")} == set(stages),
            f"{label} {mode}: unexpected evidence")
    print(f"  {name} {mode} recording and stub: verified Profile, 111 bytes, SHA-256, bindings and typed data")
    return {stage: Evidence(runs[f"{stage}-reference"], exchange / f"{stage}-reference.json")
            for stage in ("recording", "stub")}


def verify_adapter(directory, mode):
    for selection, minimum in (("request", 4), ("GET", 4), ("response", 7), ("adapter", 11)):
        required_suite(directory, f"HTTP {selection}", mode, f"graphql_client_http.HTTP {selection} ", minimum)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="graphql-client-http-offline-") as temp:
        for mode in ("debug", "release"):
            work = Path(temp) / mode
            verify_adapter(ROOT, mode)
            generated = generate_examples(work / "examples", mode)
            for name in CONSUMERS:
                verify_offline(work / name, name, mode, generated)

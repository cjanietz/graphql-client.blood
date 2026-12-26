"""Run the optional HTTP adapter and both generated Profile callers without a listener."""

import json
import secrets
import shutil
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Optional

from checks import (GRAPHQL, GRAPHQL_HASH, HTTP_HASHES, ROOT, CheckError, blood_json, check_and_lint, check_http_dep, offline_lock,
                    require, required_suite, run)
from example_generation import generate_examples, install_examples
from profile import compare_request
from reference import PROFILE, expected
from runtime_checks import CONSUMERS, HOST
from workspace import WORKSPACE_FILES, copy_workspace

CLIENT = ROOT / "tests/http_client"
COMBINED = ("combined-named", "combined-projection")
CALLERS = CONSUMERS + COMBINED
STAGES = ("recording", "stub", "live")


def proof_tokens():
    return {(name, via): secrets.token_hex(16) for name in CALLERS for via in STAGES}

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
    require(name in CALLERS and not dest.exists(), f"{label}: unknown or stale application")
    combined = name in COMBINED
    caller = name.split("-")[-1]
    dsl = combined or caller == "projection"
    members = ["pkg/runtime", "pkg/http"]
    if dsl:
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
    if dsl:
        manifest = manifest.replace("deps: [", 'deps: [\n        Dep { name: "graphql_client_dsl", caps: [] }')
    if live:
        manifest = manifest.replace("test_caps: [.Fs]", 'entry: "sample.main"')
    (app / "package.blood").write_text(manifest)
    module = "shop" if caller == "named" else "catalog"
    def stage(src, filename=None):
        code = src.read_text()
        if combined:
            code = code.replace(module + ".", "store.")
        (app / (filename or src.name)).write_text(code)

    for src in (HOST / caller / "cases.blood", CLIENT / f"{caller}.blood", CLIENT / "common.blood",
                CLIENT / ("live.blood" if live else "offline_tests.blood")):
        stage(src)
    if not live:
        stage(ROOT / "examples" / f"{caller}.blood.example", "producer.blood")
    elif combined:
        stage(CLIENT / f"{name}.blood", "combined_faults.blood")
    else:
        stage(CLIENT / "standalone.blood")
    install_examples(app, mode, ("store" if combined else module,), generated)
    run(dest, "blood", "pkg", "lock", "--offline")
    deps = offline_lock(dest)
    expected_packages = set(HTTP_HASHES) | ({"graphql"} if dsl else set())
    require(len(deps) == len(expected_packages) and {d["name"] for d in deps} == expected_packages,
            f"{label}: unexpected dependency graph")
    for package in deps:
        if package["name"] == "graphql":
            require((package["rev"], package["hash"]) == (GRAPHQL, GRAPHQL_HASH), f"{label}: wrong GraphQL")
        else:
            check_http_dep(package, label)
    info = blood_json(dest, "pkg", "info", "sample")
    direct = {"graphql_client", "graphql_client_http", "http"}
    if dsl:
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


def check_offline(actual, label, case="reference"):
    check_profile(actual, label, case)
    require(actual.get("reply") == expected(PROFILE / "expected")[2], f"{label}: raw reply differs")


def verify_offline(dest, name, mode, generated, tokens):
    stage_client(dest, name, mode, generated)
    label = f"HTTP offline {name}"
    exchange = dest / "exchange"
    exchange.mkdir()
    stages = [f"{via}-{case}" for via in ("recording", "stub") for case in BINDINGS] + ["stub-extended"]
    runs = {stage: tokens[name, stage.split("-")[0]] if stage.endswith("-reference")
            else secrets.token_hex(16) for stage in stages}
    for stage, token in runs.items():
        (exchange / f"{stage}.id").write_text(token)
    required_suite(dest, label, mode, "sample.HTTP consumer ", 5)
    for stage, token in runs.items():
        context = f"{label} {mode} {stage}"
        path = exchange / f"{stage}.json"
        check_offline(read_evidence(path, token, context), context, stage.split("-")[1])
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
            tokens = proof_tokens()
            for name in CALLERS:
                verify_offline(work / name, name, mode, generated, tokens)

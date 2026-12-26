"""Exercise the public client runtime with two independent, staged producers."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, CheckError, blood_json, check_and_lint, rejected, require, test_suite
from interop import verify_server
from profile import compare_request
from reference import PROFILE, expected, read_json
from workspace import copy_workspace, runtime_workspace

CONSUMERS = ("named", "projection")
HOST = ROOT / "tests/runtime"


def required_suite(dest, name, mode, selection, minimum):
    tests = test_suite(dest, name, mode, selection)
    require(len(tests) >= minimum, f"{name} {mode}: missing required cases")
    # Blood 0.0.20 refuses a zero-match filter before it returns suite counts.
    try:
        test_suite(dest, name, mode, selection + "intentionally absent case")
    except CheckError as error:
        require(f"{name} {mode}:" in str(error) and
                ("no matching tests" in str(error) or "empty or incomplete test selection" in str(error)),
                f"Unexpected empty-selection failure: {error}")
    else:
        raise CheckError(f"{name} {mode}: an empty selection passed")


def stage_consumer(dest, name):
    require(name in CONSUMERS, f"Unknown consumer {name}")
    require(not dest.exists(), f"{name} request: stale consumer directory")
    if name == "named":
        app = runtime_workspace(dest)
        dependencies = ["graphql_client"]
    else:
        copy_workspace(dest)
        shutil.copytree(ROOT / ".blood/pkgs", dest / ".blood/pkgs")
        app = dest / "pkg/sample"
        dependencies = ["graphql", "graphql_client"]
        for filename in ("root.graphqls", "posts.graphqls"):
            shutil.copyfile(PROFILE / "schema" / filename, dest / filename)
    shutil.copytree(HOST / name, app)
    shutil.copyfile(HOST / "host_tests.blood", app / "host_tests.blood")
    shutil.copyfile(ROOT / "examples" / f"{name}.blood.example", app / "producer.blood")
    (dest / "exchange").mkdir()
    check_and_lint(dest, name)
    info = blood_json(dest, "pkg", "info", "sample")
    require(sorted(info["deps"]) == dependencies and not info["caps"] and not info["allow_ffi"],
            f"{name}: unexpected dependencies or application grants")


def observations(exchange, label):
    reference, digest, _ = expected(PROFILE / "expected")
    bindings = {"reference": reference["variables"], "quoted": {"id": 'a"b', "first": 3},
                "page": {"id": "42", "first": 7}, "escaped": {"id": 'a"b\\λ', "first": 5}}
    for case, variables in bindings.items():
        path = exchange / f"{case}.json"
        require(path.is_file(), f"{label} request: missing {case}")
        compare_request(f"{label} request {case}", read_json(path),
                        dict(reference, variables=variables), digest)
    require({p.name for p in exchange.iterdir()} == {f"{case}.json" for case in bindings},
            f"{label} request: unexpected observation")
    return exchange / "reference.json"


def verify_runtime_consumer(dest, name, mode):
    label = f"{name} {mode}"
    stage_consumer(dest, name)
    required_suite(dest, name, mode, "sample.consumer ", 6 if name == "projection" else 5)
    exchange = dest / "exchange"
    request = observations(exchange, label)
    damaged = dest / "damaged"
    shutil.copytree(exchange, damaged)
    path = damaged / "reference.json"
    changed = read_json(path)
    changed["variables"]["first"] = 4
    path.write_text(json.dumps(changed))
    with rejected(f"{label} request reference: variables differ"):
        observations(damaged, label)
    path.unlink()
    with rejected(f"{label} request: missing reference"):
        observations(damaged, label)
    shutil.copyfile(damaged / "quoted.json", path)
    with rejected(f"{label} request reference: variables differ"):
        observations(damaged, label)
    with rejected(f"{name} request: stale consumer directory"):
        stage_consumer(dest, name)
    print(f"  {label} recorded 111 bytes, verified variables and digest")
    return request


def return_reply(source, dest, label, expected_reply):
    require(source.is_file() and not source.is_symlink(), f"{label} reply: missing server output")
    require(not dest.exists(), f"{label} reply: stale consumer input")
    payload = source.read_bytes()
    try:
        actual = json.loads(payload)
    except ValueError as error:
        raise CheckError(f"{label} reply: invalid JSON") from error
    require(actual == expected_reply, f"{label} reply: response differs")
    dest.write_bytes(payload)


def round_trip(server, mode, name, observed):
    label = f"{name} {mode}"
    reply = verify_server(server, mode, observed, f"{name} server")
    _, _, reference = expected(PROFILE / "expected")
    output = observed.parent / "response.json"
    with TemporaryDirectory() as scratch:
        bad = Path(scratch) / "response.json"
        with rejected(f"{label} reply: missing server output"):
            return_reply(bad, output, label, reference)
        for value in (observed.read_bytes(), reply.read_bytes().replace(b"Ada", b"Eve")):
            bad.write_bytes(value)
            with rejected(f"{label} reply: response differs"):
                return_reply(bad, output, label, reference)
        bad.write_bytes(reply.read_bytes()[:-2])
        with rejected(f"{label} reply: invalid JSON"):
            return_reply(bad, output, label, reference)
    require(not output.exists(), f"{label} reply: failed handoff produced output")
    return_reply(reply, output, label, reference)
    with rejected(f"{label} reply: stale consumer input"):
        return_reply(reply, output, label, reference)
    with rejected(f"{name} server {mode}: stale server directory"):
        verify_server(server, mode, observed, f"{name} server")
    test_suite(observed.parent.parent, f"{name} reply", mode, "sample.returned server reply")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("consumer", choices=CONSUMERS)
    parser.add_argument("--server", action="store_true", help="execute each observation and decode the server reply")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        for mode in ("debug", "release"):
            work = Path(temp) / mode
            observed = verify_runtime_consumer(work / args.consumer, args.consumer, mode)
            if args.server:
                round_trip(work / "server", mode, args.consumer, observed)

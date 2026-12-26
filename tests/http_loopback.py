"""Run the generated Blood callers against isolated loopback processes."""

import json
import secrets
import socket
import subprocess
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qsl, urlsplit

from checks import CheckError, rejected, require, run
from example_generation import generate_examples
from http_checks import (CALLERS, COMBINED, STAGES, Evidence, check_offline, check_profile, proof_tokens,
                         read_evidence, stage_client, verify_offline)
from http_peers import CASES, HOST, peer
from http_server import build_server, install_schema
from profile import compare_request
from reference import PROFILE, expected, sha256
from runtime_checks import CONSUMERS

DEADLINE = 10


@contextmanager
def process(command, cwd):
    # A fixture cannot block on stdout or print a credential or response on failure.
    child = subprocess.Popen(command, cwd=cwd, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        yield child
    finally:
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=2)


def await_file(path, child, label, timeout=DEADLINE):
    end = time.monotonic() + timeout
    while not path.is_file():
        require(child.poll() is None, f"{label}: process exited before {path.name}")
        require(time.monotonic() < end, f"{label}: timeout waiting for {path.name}")
        time.sleep(0.01)


@contextmanager
def listener(binary, label, control=None, trace=None):
    """The actual Blood listener chooses an OS port and signals readiness without a request."""
    with TemporaryDirectory(prefix="graphql-profile-listener-") as temp:
        directory = Path(temp)
        install_schema(directory)
        if control == "startup":
            (directory / "root.graphqls").write_text("type {")
        with process([binary], directory) as child:
            if trace is not None:
                trace.update(child=child, scratch=directory)
            ready = directory / "ready"
            await_file(ready, child, label)
            port = int(ready.read_text())
            require(0 < port <= 65535, f"{label}: invalid port")
            if trace is not None:
                trace["port"] = port
            if control == "timeout":
                await_file(directory / "absent", child, label, timeout=0.1)
            yield port, directory, child


def check_lifecycle(binary, mode):
    label = f"HTTP listener {mode}"
    for control, message in (("startup", "process exited before ready"), ("timeout", "timeout waiting for absent"),
                             ("assertion", "forced assertion")):
        trace = {}
        with rejected(f"{label}: {message}"):
            with listener(binary, label, control, trace):
                require(control != "assertion", f"{label}: forced assertion")
        require(trace["child"].returncode is not None and not trace["scratch"].exists(),
                f"{label}: leaked process or directory after {control}")
        if "port" in trace:
            with socket.socket() as sock:
                sock.settimeout(1)
                require(sock.connect_ex((HOST, trace["port"])) != 0,
                        f"{label}: leaked listener after {control}")
    print(f"{label}: startup failure, timeout and failed assertion cleaned up")


def build_client(dest, name, mode, generated):
    stage_client(dest, name, mode, generated, live=True)
    binary = dest / "call-profile"
    flag = "--release" if mode == "release" else "--dev"
    run(dest, "blood", "--frozen", "build", "sample.main", flag, "-o", str(binary))
    require(binary.is_file(), f"HTTP {name} {mode}: missing executable")
    return binary


def invoke(binary, directory, port, token, case, label):
    with process([binary, str(port), token, case], directory) as child:
        try:
            code = child.wait(timeout=DEADLINE)
        except subprocess.TimeoutExpired as error:
            raise CheckError(f"{label}: client exceeded harness deadline") from error
        require(code == 0, f"{label}: client failed ({code})")
    return read_evidence(directory / "client.json", token, label)


def received_request(wire, label, case):
    method = "GET" if case == "get" else "POST"
    require(wire.get("method") == method, f"{label}: wrong method")
    if method == "POST":
        require(wire.get("target") == "/graphql", f"{label}: wrong endpoint")
        return json.loads(wire["body"])
    url = urlsplit(wire["target"])
    require(wire["body"] == "" and url.path == "/graphql", f"{label}: invalid GET")
    pairs = parse_qsl(url.query, keep_blank_values=True, strict_parsing=True, errors="strict")
    require([k for k, _ in pairs] == ["query", "operationName", "variables"],
            f"{label}: wrong GET parameters")
    request = dict(pairs)
    request["variables"] = json.loads(request["variables"])
    return request


def received_reply(wire, label, case, token):
    require(isinstance(wire.get("response"), str), f"{label}: missing response")
    head, body = wire["response"].split("\r\n\r\n", 1)
    status, *lines = head.split("\r\n")
    headers = {k.lower(): v.strip() for k, v in (line.split(":", 1) for line in lines)}
    code = {"denied": 401, "invalid": 400}.get(case, 200)
    media = "application/json" if case == "denied" else "application/graphql-response+json"
    require(status.startswith(f"HTTP/1.1 {code} ") and headers.get("content-type") == media and
            headers.get("content-length") == str(len(body.encode())), f"{label}: response headers differ")
    if case != "denied":
        require(headers.get("x-request-id") == token, f"{label}: wrong request identifier")
    return json.loads(body)


def check_exchange(evidence, label, case):
    client = read_evidence(evidence.client, evidence.token, label)
    wire = read_evidence(evidence.server, evidence.token, f"{label} server")
    request, digest, response = expected(PROFILE / "expected")
    try:
        actual = received_request(wire, label, case)
        reply = received_reply(wire, label, case, evidence.token)
        if case == "invalid":
            require(actual == {"operationName": "Invalid", "query": "query Invalid { nonexistent }",
                               "variables": {}}, f"{label}: invalid operation differs")
            digest = sha256(actual["query"])
        else:
            compare_request(label, actual, request, digest)
        require(wire.get("digest") == digest, f"{label}: received digest differs")
        resolver = wire.get("resolver")
        if case in ("invalid", "denied"):
            require(resolver == {"calls": 0, "id": "", "first": -1}, f"{label}: unexpected resolver call")
            require(reply.get("errors") and "data" not in reply, f"{label}: expected errors only")
            if case == "denied":
                require(client.get("rejected") == 401, f"{label}: expected HTTP rejection")
            else:
                require(client.get("errors") == len(reply["errors"]), f"{label}: validation errors lost")
            return
        require(resolver == {"calls": 5, "id": "42", "first": 3} and type(resolver["first"]) is int,
                f"{label}: resolver arguments differ")
        require(json.loads(client["prepared"]) == actual, f"{label}: prepared operation differs")
        if case != "get":
            require(wire["body"].encode() == client["prepared"].encode(), f"{label}: received POST bytes differ")
        check_profile({"request": actual, "result": client.get("result")}, label)
        if case == "partial":
            require(reply.get("data") == response["data"] and len(reply.get("errors", [])) == 1
                    and reply["errors"][0]["path"] == ["user", "label"] and client.get("errors") == 1,
                    f"{label}: expected partial execution")
        else:
            require(reply == response and client.get("errors") == 0, f"{label}: server response differs")
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        raise CheckError(f"{label}: malformed exchange") from error


def run_live(server, client, work, mode, name, reference_token):
    """A fresh listener per caller has no golden inputs. Count only real exchanges."""
    label = f"HTTP {mode} {name} live"
    with listener(server, label) as (port, directory, child):
        for sequence, case in enumerate(("restricted", "post", "get", "denied", "invalid", "partial")):
            scratch = work / case
            scratch.mkdir(parents=True)
            token = reference_token if case == "post" else secrets.token_hex(16)
            context = f"{label} {case}"
            result = invoke(client, scratch, port, token, case, context)
            if case == "restricted":
                require(result.get("unavailable") and not list(directory.glob("exchange-*.json")),
                        f"{context}: native restrictions bypassed")
                continue
            received = directory / f"exchange-{sequence}.json"
            await_file(received, child, context)
            evidence = Evidence(token, scratch / "client.json", scratch / "server.json")
            evidence.server.write_bytes(received.read_bytes())
            check_exchange(evidence, context, case)
            if case == "post":
                reference = evidence
        require(len(list(directory.glob("exchange-*.json"))) == 5, f"{label}: unexpected wire attempt")
    print(f"{label}: 5 exchanges verified, default provider refused loopback")
    return reference


def check_stage(stage, evidence, label):
    if stage == "live":
        check_exchange(evidence, label, "post")
    else:
        check_offline(read_evidence(evidence.client, evidence.token, label), label)


def check_controls(stage, evidence, label):
    """Damage copies of actual outputs. A different run or another producer cannot fill a gap."""
    with TemporaryDirectory() as temp:
        path = Path(temp) / "copy.json"
        client = replace(evidence, client=path)
        with rejected(f"{label}: missing observation"):
            check_stage(stage, client, label)
        path.write_bytes(evidence.client.read_bytes())
        actual = json.loads(path.read_bytes())
        with rejected(f"{label}: stale observation"):
            check_stage(stage, replace(client, token=secrets.token_hex(16)), label)
        path.write_text(json.dumps(dict(actual, result=None)))
        with rejected(f"{label}: typed result differs"):
            check_stage(stage, client, label)
        if stage != "live":
            path.write_text(json.dumps(dict(actual, reply=None)))
            with rejected(f"{label}: raw reply differs"):
                check_stage(stage, client, label)
            actual["request"]["query"] += " "
            path.write_text(json.dumps(actual))
            with rejected(f"{label}: query differs"):
                check_stage(stage, client, label)
            return
        server = replace(evidence, server=path)
        original = json.loads(evidence.server.read_bytes())
        for field, value, message in (
            ("digest", "0" * 64, "received digest differs"),
            ("body", original["body"].replace("Profile", "Stale", 1), "operationName differs"),
            ("resolver", dict(original["resolver"], first=4), "resolver arguments differ"),
            ("response", original["response"].replace("Ada", "Eve"), "server response differs"),
            ("response", None, "missing response"),
        ):
            path.write_text(json.dumps(dict(original, **{field: value})))
            with rejected(f"{label}: {message}"):
                check_stage(stage, server, label)
        path.unlink()
        with rejected(f"{label} server: missing observation"):
            check_stage(stage, server, label)
        path.write_bytes(evidence.server.read_bytes())
        fresh = replace(server, token=secrets.token_hex(16), client=Path(temp) / "new-client.json")
        fresh.client.write_text(json.dumps(dict(actual, run=fresh.token)))
        with rejected(f"{label} server: stale observation"):
            check_stage(stage, fresh, label)


def check_group(observations, tokens, mode, callers):
    required = {(name, stage) for name in callers for stage in STAGES}
    require(len(required) == 6 and set(observations) == required, f"HTTP {mode}: missing or extra observations")
    seen = set()
    for (name, stage), evidence in observations.items():
        label = f"HTTP {mode} {name} {stage}"
        require(evidence.token not in seen, f"{label}: repeated run identifier")
        require(evidence.token == tokens[name, stage], f"{label}: wrong caller or run")
        seen.add(evidence.token)
        check_stage(stage, evidence, label)


def verify_six(observations, tokens, mode, callers):
    check_group(observations, tokens, mode, callers)
    for (name, stage), evidence in observations.items():
        label = f"HTTP {mode} {name} {stage}"
        check_controls(stage, evidence, label)
        key = name, stage
        other = callers[1] if name == callers[0] else callers[0]
        damage = observations.copy()
        del damage[key]
        with rejected(f"HTTP {mode}: missing or extra observations"):
            check_group(damage, tokens, mode, callers)
        damage[key] = observations[other, stage]
        with rejected(f"{label}: wrong caller or run"):
            check_group({key: damage[key], **damage}, tokens, mode, callers)
        with rejected(f"{label}: wrong caller or run"):
            check_group(observations, {**tokens, key: secrets.token_hex(16)}, mode, callers)
    print(f"HTTP {mode} {', '.join(callers)}: all six Profile observations and negative controls passed")


def verify_fault_cases(binary, mode, caller=None):
    require(len(CASES) == 9, f"HTTP faults {mode}: incomplete peer selection")
    for case, category in CASES.items():
        if caller and case not in ("lost", "withheld", "cancel", "malformed"):
            continue
        label = f"HTTP fault {mode} {caller or 'probe'} {case}"
        token = secrets.token_hex(16)
        with TemporaryDirectory(prefix="graphql-client-peer-") as temp:
            directory = Path(temp)
            with peer("target", directory, token) as sink:
                with peer(case, directory, token, sink.port, caller) as source:
                    result = invoke(binary, directory, source.port, token, case, label)
            require(not source.failure and source.attempts == source.requests == 1,
                    f"{label}: expected exactly one matching attempt")
            require(sink.attempts == 0, f"{label}: redirect target received traffic")
            require(result.get("category") == category and result.get("reads") == 0,
                    f"{label}: wrong outcome or reader called")
            if case in ("lost", "withheld"):
                require(source.writes == 1 and (directory / "writes").read_text() == f"{token} 1\n",
                        f"{label}: expected one durable write")
            if case == "cancel":
                require((directory / "received").read_text() == token and result["elapsed_ms"] < 3000,
                        f"{label}: cancellation missed the receipt signal")
            if case == "slow":
                chunks = source.chunks
                require(800 <= result["elapsed_ms"] < 3000 and len(chunks) >= 3 and
                        chunks[-1] - chunks[0] > 0.65 and
                        all(b - a < 0.4 for a, b in zip(chunks, chunks[1:])),
                        f"{label}: total deadline not demonstrated with sub-idle chunks")
        print(f"{label}: {category}, one attempt and zero reads")


def verify_faults(clients, mode):
    verify_fault_cases(clients["projection"], mode)
    for caller in COMBINED:
        verify_fault_cases(clients[caller], mode, caller)
    with TemporaryDirectory(prefix="graphql-peer-cleanup-") as temp:
        with rejected("forced peer failure"):
            with peer("target", Path(temp), "unused") as fixture:
                require(False, "forced peer failure")
        require(fixture.socket.fileno() == -1, "Fault peer left a listener after failure")


def verify_loopback(work, mode, generated, offline, tokens):
    server = build_server(work / "server", mode)
    check_lifecycle(server, mode)
    observations = dict(offline)
    clients = {}
    for name in CALLERS:
        client = build_client(work / f"{name}-app", name, mode, generated)
        label = f"HTTP {mode} {name} bad port"
        with TemporaryDirectory() as temp, rejected(f"{label}: client failed (3)"):
            invoke(client, Path(temp), 0, secrets.token_hex(16), "post", label)
        clients[name] = client
        observations[name, "live"] = run_live(server, client, work / name, mode, name, tokens[name, "live"])
    require(set(observations) == set(tokens) and len({e.token for e in observations.values()}) == 12,
            f"HTTP {mode}: missing or duplicate evidence")
    for group in (CONSUMERS, COMBINED):
        verify_six({key: e for key, e in observations.items() if key[0] in group}, tokens, mode, group)
    return clients


if __name__ == "__main__":
    with TemporaryDirectory(prefix="graphql-client-loopback-") as temp:
        for mode in ("debug", "release"):
            work = Path(temp) / mode
            generated = generate_examples(work / "examples", mode)
            offline = {}
            tokens = proof_tokens()
            for name in CALLERS:
                checks = verify_offline(work / f"{name}-offline", name, mode, generated, tokens)
                offline.update({(name, stage): proof for stage, proof in checks.items()})
            clients = verify_loopback(work / "live", mode, generated, offline, tokens)
            verify_faults(clients, mode)

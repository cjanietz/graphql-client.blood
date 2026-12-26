"""Measure all three authoring modes offline. Only validated JSON goes to stdout."""

import argparse
import hashlib
import json
import math
import os
import platform
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from benchmark_cases import MODES, WORKLOADS, cases, inspect_outputs, prepare, program
from checks import ROOT, CheckError, rejected, require, run
from cli import Runner, build_cli
from reference import PROFILE
from workspace import WORKSPACE_FILES, copy_workspace, dsl_workspace, runtime_workspace

COUNT, SAMPLES = 200, 5
PROTOCOL = dict(mode="release", warmup_processes=1, measured_processes=SAMPLES,
                operations_per_phase=COUNT, runtime_summary="median", build_samples=1)


def source_id():
    digest = hashlib.sha256()
    files = [ROOT / f for f in WORKSPACE_FILES]
    files.extend([Path(__file__), ROOT / "tests/benchmark_cases.py", ROOT / "tests/dsl_benchmark/main.blood"])
    files.extend(p for p in PROFILE.rglob("*") if p.is_file())
    for path in sorted(files):
        digest.update(path.relative_to(ROOT).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def peak_mib(rss, system=sys.platform):
    require(system in ("darwin", "linux"), f"Unsupported wait4 units on {system}")
    require(type(rss) is int and rss > 0, "Invalid peak RSS")
    return rss / (1024 ** 2 if system == "darwin" else 1024)


def timed_child(cwd, args, env):
    with TemporaryFile() as output, TemporaryDirectory() as temp:
        start = time.perf_counter_ns()
        with subprocess.Popen(args, cwd=cwd, stdout=output, stderr=subprocess.STDOUT,
                              env=dict(env, TMPDIR=temp)) as proc:
            _, status, usage = os.wait4(proc.pid, 0)
            elapsed_ns = time.perf_counter_ns() - start
            proc.returncode = os.waitstatus_to_exitcode(status)
        output.seek(0)
        log = output.read().decode()
        require(proc.returncode == 0, f"{args}: exit {proc.returncode}\n{log}")
    return {"seconds": elapsed_ns / 1e9, "peak_mib": peak_mib(usage.ru_maxrss)}, log


def cli_executable(tool):
    copy_workspace(tool)
    shutil.copytree(ROOT / ".blood/pkgs", tool / ".blood/pkgs")
    run(tool, "blood", "check")
    exe = tool / "blood-gql"
    build_cli(tool, exe, "release")
    return exe


def compile_sample(dest, generated, nodes, mode):
    app = (runtime_workspace if mode == "operations" else dsl_workspace)(dest)
    shutil.copytree(generated, app / "shop/generated", ignore=shutil.ignore_patterns("*.json"))
    dependency = "graphql_client" if mode == "operations" else "graphql_client_dsl"
    (app / "package.blood").write_text(
        'Package { name: "sample", entry: "sample.main", caps: [.Clock,.Stdio], '
        'deps: [Dep { name: "' + dependency + '", caps: [] }] }\n')
    (app / "main.blood").write_text(program(nodes, mode))
    run(dest, "blood", "pkg", "lock", "--offline")
    run(dest, "blood", "check")
    exe = dest / "sample-main"
    cost, _ = timed_child(dest, ["blood", "--frozen", "build", "sample.main", "--release", "-o", str(exe)], os.environ)
    require(exe.is_file(), "Missing release executable")
    return exe, cost


def sample(output, callers, init):
    lines = [line.split() for line in output.splitlines()]
    require(len(lines) == len(callers) + int(init), "Incomplete runtime sample")
    result = {}
    if init:
        first = lines.pop(0)
        require(len(first) == 2 and first[0] == "init" and first[1].isdigit() and int(first[1]) > 0,
                "Invalid initialization")
        result["init_ms"] = int(first[1]) / 1e6
    for case, row in zip(callers, lines):
        require(len(row) == 6 and row[0] == case.key and all(v.isdigit() for v in row[1:]),
                f"{case.key}: invalid runtime record")
        count, wire, value, build_ns, decode_ns = map(int, row[1:])
        require(count == COUNT and wire == len(case.wire.encode()) * count and value == len(case.value) * count,
                f"{case.key}: invalid count or checksum")
        require(min(build_ns, decode_ns) > 0, f"{case.key}: invalid timings")
        result[case.key + "/build_us"] = build_ns / count / 1e3
        result[case.key + "/replies_per_s"] = count * 1e9 / decode_ns
    return result


def summarize(rows, callers, init):
    keys = {c.key + "/" + k for c in callers for k in ("build_us", "replies_per_s")}
    if init:
        keys.add("init_ms")
    require(len(rows) == SAMPLES and all(set(s) == keys for s in rows), "Incomplete set of measurements")
    for row in rows:
        require(all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in row.values()),
                "Invalid measurement")
    return {k: statistics.median(row[k] for row in rows) for k in sorted(keys)}


def verified_callers(callers):
    return {c.key: dict(wire_sha256=hashlib.sha256(c.wire.encode()).hexdigest(), result=c.value) for c in callers}


def measure(work, exe, nodes, mode):
    project = work / "inputs"
    item = prepare(project, nodes, mode)
    generation, log = timed_child(project, [exe, "generate"], {"PATH": "", "HOME": str(project)})
    require("shop full generated" in log, "CLI did not publish new files")
    generated = project / item["out"]
    sizes = inspect_outputs(generated, nodes, mode)
    binary, compile_cost = compile_sample(work / "app", generated, nodes, mode)
    callers, init = cases(nodes, mode), mode != "operations"

    def run_sample():
        return sample(run(binary.parent, str(binary)), callers, init)

    run_sample()  # Discard one complete, verified process before measuring.
    rows = [run_sample() for _ in range(SAMPLES)]
    medians = summarize(rows, callers, init)
    Runner(exe).call(project, "check", readonly=project, expect=("shop full current",))
    return dict(**sizes, generation=generation, compilation=compile_cost, verified=verified_callers(callers),
                init_ms=medians.get("init_ms"), median=medians, samples=rows)


def check_record(row, nodes, mode):
    callers, init = cases(nodes, mode), mode != "operations"
    for phase in ("generation", "compilation"):
        cost = row.get(phase, {})
        require(set(cost) == {"seconds", "peak_mib"} and
                all(type(v) in (float, int) and math.isfinite(v) and v > 0 for v in cost.values()),
                f"Invalid {phase} cost")
    medians = summarize(row.get("samples", []), callers, init)
    require(row.get("median") == medians and "init_ms" in row and row["init_ms"] == medians.get("init_ms"),
            "Missing or inconsistent runtime summary")
    require(row.get("verified") == verified_callers(callers), "Wrong requests or results")
    require(row.get("scopes") == (nodes + 3 if init else 0), "Incorrect scope count")
    totals = row.get("output", {})
    require(set(totals) == {"operations", "dsl", "shared", "fragments"}, "Missing output roles")
    for role, counts in totals.items():
        require(set(counts) == {"files", "bytes"} and all(type(v) is int and v >= 0 for v in counts.values())
                and bool(counts["files"]) == bool(counts["bytes"]), f"Invalid {role} sizes")
    require(totals["operations"]["files"] == (0 if mode == "dsl" else len(WORKLOADS[nodes]))
            and bool(totals["dsl"]["files"]) == init and totals["shared"]["files"] > 0
            and totals["fragments"]["files"] == 0, "Incorrect roles")
    return {k: row[k] for k in ("verified", "scopes", "output")}


def deterministic(report):
    require(report.get("protocol") == PROTOCOL, "Unexpected benchmark protocol")
    require(all(report.get(k) for k in ("source_sha256", "blood", "platform", "machine")), "Missing environment")
    rows = report.get("workloads", {})
    result = {}
    for nodes in WORKLOADS:
        for mode in MODES:
            key = f"{nodes}-{mode}"
            require(key in rows, f"Missing workload {key}")
            try:
                result[key] = check_record(rows[key], nodes, mode)
            except CheckError as error:
                raise CheckError(f"{key}: {error}") from error
    require(len(rows) == len(result), "Unexpected workloads")
    return result


def compare(first, second):
    require(deterministic(first) == deterministic(second), "Workload counts, sizes or results changed")
    require(first["source_sha256"] == second["source_sha256"] and first["blood"] == second["blood"],
            "Compare the same sources and toolchain")


def measurement_controls():
    require(peak_mib(2 ** 20, "darwin") == peak_mib(1024, "linux") == 1, "Wrong peak RSS units")
    with rejected("Invalid peak RSS"):
        peak_mib(0)
    with rejected("Unsupported wait4 units"):
        peak_mib(1, "unknown")
    callers = cases(0, "operations")
    name = callers[0].key
    text = f"{name} 200 {len(callers[0].wire)*200} 1800 200000 1000000000"
    row = sample(text, callers, False)
    require(row == {name + "/build_us": 1, name + "/replies_per_s": 200}, "Wrong runtime units")
    require(sample("init 1000000\n" + text, callers, True)["init_ms"] == 1, "Wrong init units")
    for before, after, reason in [(name, "other", "invalid runtime record"), ("200 ", "199 ", "invalid count"),
                                  ("1800 ", "1801 ", "invalid count"), ("200000 ", "0 ", "invalid timings")]:
        with rejected(reason):
            sample(text.replace(before, after, 1), callers, False)
    with rejected("Incomplete runtime sample"):
        sample(text, callers, True)
    with rejected("Incomplete set"):
        summarize([row] * (SAMPLES - 1), callers, False)
    with rejected("Invalid measurement"):
        summarize([{**row, name + "/build_us": math.nan}] * SAMPLES, callers, False)
    cost = {"seconds": 1, "peak_mib": 1}
    out = {k: {"files": n, "bytes": n * 100} for k, n in {"shared": 1, "operations": 1, "dsl": 0, "fragments": 0}.items()}
    good = dict(scopes=0, output=out, generation=cost, compilation=cost, verified=verified_callers(callers),
                init_ms=None, median=row, samples=[row] * SAMPLES)
    for invalid, reason in [(dict(generation={"seconds": 1}), "Invalid generation"),
                             (dict(compilation=dict(cost, peak_mib=-2)), "Invalid compilation"),
                             (dict(output={}), "Missing output"), (dict(verified={}), "Wrong requests"),
                             (dict(init_ms=3), "runtime summary")]:
        with rejected(reason):
            check_record({**good, **invalid}, 0, "operations")
    slow = {k: v * 20 if k.endswith("build_us") else v / 20 for k, v in row.items()}
    changed = dict(good, generation=dict(cost, seconds=100), samples=[slow] * SAMPLES, median=slow)
    require(check_record(good, 0, "operations") == check_record(changed, 0, "operations"),
            "Elapsed time affected portable checks")


def benchmark(root):
    measurement_controls()
    version = run(ROOT, "blood", "-V").strip()
    require(version.split()[:2] == ["blood", "0.0.20"], "Use Blood 0.0.20")
    report = dict(platform=platform.platform(), machine=platform.machine(), blood=version,
                  source_sha256=source_id(), protocol=PROTOCOL, workloads={})
    exe = cli_executable(root / "tool")
    for nodes in WORKLOADS:
        for mode in MODES:
            key = f"{nodes}-{mode}"
            print(f"Measuring {key}", file=sys.stderr, flush=True)
            try:
                report["workloads"][key] = measure(root / key, exe, nodes, mode)
            except (CheckError, OSError, ValueError) as error:
                raise CheckError(f"{key}: {error}") from error
    require(report["source_sha256"] == source_id(), "Benchmark inputs changed during measurement")
    deterministic(report)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare", type=Path, help="Require unchanged counts and values from this previous JSON run")
    options = parser.parse_args()
    with TemporaryDirectory(prefix="blood-client-benchmark-") as temp:
        result = benchmark(Path(temp))
    if options.compare:
        compare(json.loads(options.compare.read_bytes()), result)
    print(json.dumps(result, indent=2, allow_nan=False))

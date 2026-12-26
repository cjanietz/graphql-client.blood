"""Measure schema growth and two traversal depths on a recursive graph, offline."""

import os
import platform
import re
import shutil
import statistics
import subprocess
import sys
import time
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from checks import ROOT, require, run
from cli import Runner, build_cli, configure, target
from dsl_apps import instrument
from operations import sources
from workspace import copy_workspace, dsl_workspace


def generate(cli, project, nodes):
    # The Profile types also drive the independent compilation-count probe.
    schema = project / "schema"
    shutil.copytree(ROOT / "tests/fixtures/profile/schema", schema, ignore=shutil.ignore_patterns("*.json"))
    types = ["extend type Query { start: Node0! }"]
    for i in range(nodes):
        types.append(f"type Node{i} {{ id: ID! next: Node{(i+1) % nodes}! children: [Node{i}!]! }}")
    (schema / "nodes.graphqls").write_text("\n".join(types) + "\n")
    item = target(namespace="sample.shop", schema=["schema/*.graphqls"])
    configure(project, item)
    cli.call(project, "generate", expect=("shop full generated",))
    out = project / item["out"]
    files = sources(out)
    scopes = [name for content in files.values()
              for name in re.findall(rb"^pub struct (\w+)Fields \{", content, re.MULTILINE)]
    expected = {b"Query", b"User", b"Post", *(f"Node{i}".encode() for i in range(nodes))}
    require(set(scopes) == expected and len(scopes) == len(expected), "Missing or expanded recursive scope")
    size = sum(map(len, files.values()))
    configure(project, dict(item, limits={"outputBytes": size - 1}))
    cli.call(project, "generate", status=2, readonly=project, expect=("OUTPUT_BYTES",))
    configure(project, dict(item, limits={"outputBytes": size}))
    cli.call(project, "check", readonly=project, expect=("shop full current",))
    return out, size, len(scopes)


def compile_sample(work, generated):
    app = dsl_workspace(work)
    shutil.copytree(generated, app / "shop/generated", ignore=shutil.ignore_patterns("*.json"))
    shutil.copyfile(ROOT / "tests/dsl_benchmark/main.blood", app / "main.blood")
    (app / "package.blood").write_text(
        'Package { name: "sample", entry: "sample.main", caps: [.Clock,.Stdio], '
        'deps: [Dep { name: "graphql_client_dsl", caps: [] }] }\n')
    run(work, "blood", "pkg", "lock", "--offline")
    run(work, "blood", "check")
    exe = work / "walk"
    with TemporaryFile() as output, TemporaryDirectory() as temp:
        start = time.perf_counter()
        proc = subprocess.Popen(["blood", "--frozen", "build", "sample.main", "--release", "-o", str(exe)],
                                cwd=work, stdout=output, stderr=subprocess.STDOUT, env=dict(os.environ, TMPDIR=temp))
        _, status, usage = os.wait4(proc.pid, 0)
        elapsed = time.perf_counter() - start
        proc.returncode = os.waitstatus_to_exitcode(status)
        output.seek(0)
        require(proc.returncode == 0 and exe.is_file(), output.read().decode())
    peak_mib = usage.ru_maxrss / (1024 ** 2 if sys.platform == "darwin" else 1024)
    require(peak_mib > 0, "Missing compiler memory data")
    return exe, elapsed, peak_mib


def measure(exe):
    n, short, deep, init_ns, short_ns, deep_ns = map(int, run(exe.parent, str(exe)).split())
    require(n == 200 and 0 < short < deep and min(init_ns, short_ns, deep_ns) > 0, "Invalid measurement")
    return init_ns / 1e6, short_ns / n / 1e3, deep_ns / n / 1e3


def benchmark(root):
    tool = root / "tool"
    copy_workspace(tool)
    shutil.copytree(ROOT / ".blood/pkgs", tool / ".blood/pkgs")
    run(tool, "blood", "check")
    exe = tool / "blood-gql"
    build_cli(tool, exe, "release")
    cli = Runner(exe)
    print(platform.system(), platform.machine(), run(tool, "blood", "-V").strip(), flush=True)
    for count in (8, 128):
        work = root / str(count)
        project = work / "input"
        generated, size, scopes = generate(cli, project, count)
        binary, seconds, peak = compile_sample(work / "app", generated)
        init, short, deep = map(statistics.median, zip(*(measure(binary) for _ in range(5))))
        cli.call(project, "check", readonly=project, expect=("shop full current",))
        print(f"{count} nodes, {scopes} scopes, {size} bytes, release {seconds:.2f} s, peak {peak:.1f} MiB, "
              f"init {init:.3f} ms, 1 next {short:.1f} us/op, 8 next {deep:.1f} us/op", flush=True)
        instrument(work / "counts", generated)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="blood-dsl-benchmark-") as temp:
        benchmark(Path(temp))

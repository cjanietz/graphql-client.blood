"""Untimed structural limits. CI does not collect or compare machine timings."""

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from benchmark_cases import MODES, WORKLOADS, case, inspect_outputs, prepare
from checks import ROOT, require
from cli import Runner, configure
from codegen import literal
from dsl_apps import instrument
from dsl_benchmark import cli_executable, measurement_controls
from operations import sources
from reference import PROFILE

GRAPH = """query Graph($id: ID!) { user(id: $id) { ...Card ...Card } }
fragment Card on User { ...Left ...Right }
fragment Left on User { ...Leaf }
fragment Right on User { ...Leaf }
fragment Leaf on User { name }
"""


def probe():
    text = (ROOT / "tests/dsl_benchmark/probe.blood").read_text()
    for name, tag in [("WalkOne", "SHORT"), ("WalkEight", "DEEP")]:
        caller = case(name, "selector")
        text = text.replace(f"@{tag}@", caller.build).replace(f"@{tag}_WIRE@", literal(caller.wire))
    return "\n" + text


def bounded(cli, project, nodes, mode):
    item = prepare(project, nodes, mode)
    cli.call(project, "generate", expect=("shop full generated",))
    out = project / item["out"]
    files = sources(out)
    inspect_outputs(out, nodes, mode)
    size = sum(map(len, files.values()))
    configure(project, dict(item, limits={"outputBytes": size - 1}))
    cli.call(project, "generate", status=2, readonly=project, expect=("OUTPUT_BYTES",))
    configure(project, dict(item, limits={"outputBytes": size}))
    cli.call(project, "check", readonly=project, expect=("shop full current",))
    configure(project, item)
    return out, files


def verify_structure(work, exe):
    measurement_controls()
    cli = Runner(exe)
    standalone = None
    for nodes in sorted(WORKLOADS):
        root = work / str(nodes)
        generated = {}
        for mode in MODES:
            _, generated[mode] = bounded(cli, root / mode, nodes, mode)
        if not nodes:
            standalone = generated["operations"]
            continue
        only_selectors = {k: v for k, v in generated["both"].items() if not k.startswith("operations/")}
        require(generated["dsl"] == only_selectors, "Operation depth changed the generated DSL")
        # Keep the selection fixed and add a ring outside Profile's reachable types.
        project = root / "operations"
        shutil.copyfile(PROFILE / "operations/profile.graphql", project / "queries.graphql")
        cli.call(project, "generate", expect=("shop full generated",))
        require(sources(project / "generated/shop") == standalone, "Unrelated types grew Profile")
        project = root / "both"
        (project / "queries.graphql").write_text(GRAPH)
        cli.call(project, "generate", expect=("shop full generated",))
        out = project / "generated/shop"
        graph = sources(out)
        require(len([k for k in graph if k.startswith("fragments/")]) == 4, "Expected four named fragments")
        instrument(root / "counts", out, probe())
        cli.call(project, "check", readonly=project, expect=("shop full current",))
        require(sources(out) == graph, "Measured walks mutated the generated tree")
    print(f"Structural limits: {cli.count} process checks, both ring sizes, all three modes and sample controls")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        dest = Path(temp)
        verify_structure(dest / "work", cli_executable(dest / "tool"))

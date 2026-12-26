"""Check file ownership and process-level recovery with a test-only writer."""

import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, check_and_lint, require, run
from cli import CONFIG, INVENTORY, SHARED, Runner, build_cli, configure, process_count, project, state, target
from combined_publication import combined_publication
from dsl_publication import dsl_conflicts, dsl_promotion, dsl_rollback
from operation_publication import conflicts, operation_drift, operation_rollback, promotion
from workspace import copy_workspace


def inventory(root):
    return json.loads((root / INVENTORY).read_text())


def drift(cli, root):
    root.mkdir(parents=True)
    schema = root / "api.graphqls"
    schema.write_text("enum State { ON OFF } input Patch { id: ID! } type Query { state: State }")
    cfg = configure(root, target(schema=["api.graphqls"]))
    out = root / "generated/shop"
    cli.call(root, "check", SHARED, status=1, readonly=root, expect=("missing", INVENTORY))
    require(not out.exists(), "check created an output directory")
    out.mkdir(parents=True)
    notes = out / "notes.blood"
    notes.write_text("namespace notes\n")
    untouched = state(out)["notes.blood"]
    cli.call(root, "generate", SHARED)
    initial = inventory(out)
    paths = [entry["path"] for entry in initial["files"]]
    require(paths == ["codecs.blood", "enums.blood", "inputs.blood", "scalars.blood"],
            "Inventory does not match the sorted generated paths")
    require(initial["target"] == "shop" and initial["scope"] == "shared" and
            initial["version"] == initial["generator"] == 1, "Missing ownership metadata")
    require(all(re.fullmatch("blake3:[0-9a-f]{64}", e["hash"]) for e in initial["files"]),
            "Unexpected hash format")
    require(state(out)["notes.blood"] == untouched, "Unrelated source changed")
    cli.call(root, "generate", SHARED, readonly=root, expect=("current",))
    cli.call(root, "check", SHARED, readonly=root, expect=("current",))
    (out / INVENTORY).write_text(json.dumps(initial, indent=2))
    cli.call(root, "check", SHARED, status=1, readonly=root, expect=("inventory", INVENTORY))
    prior = state(out)
    cli.call(root, "generate", SHARED)
    require(all(state(out)[p] == prior[p] for p in paths), "Inventory drift rewrote intact sources")
    (out / "inputs.blood").unlink()
    schema.write_text("input Patch { id: ID!, nickname: String } type Query { id: ID }")
    cli.call(root.parent, "check", "--config", str(cfg), SHARED, status=1, readonly=root,
             expect=("missing generated/shop/inputs.blood", "outdated generated/shop/codecs.blood",
                     "surplus generated/shop/enums.blood", "inventory"))
    cli.call(root, "generate", SHARED)
    require((out / "inputs.blood").exists() and not (out / "enums.blood").exists(),
            "Generation failed to repair missing or delete obsolete output")
    require(state(out)["notes.blood"] == untouched, "Regeneration changed a hand-written file")
    cli.call(root, "check", SHARED, readonly=root, expect=("current",))
    cli.call(root, "generate", SHARED, readonly=root, expect=("current",))
    schema.write_text("type Query { id: ID }")
    cli.call(root, "generate", SHARED)
    (out / "scalars.blood").unlink()
    cli.call(root, "check", SHARED, status=1, readonly=root, expect=("missing",))
    cli.call(root, "generate", SHARED)
    cli.call(root, "check", SHARED, readonly=root)
    (out / INVENTORY).unlink()
    for verb in ("check", "generate"):
        cli.call(root, verb, SHARED, status=2, readonly=root, expect=("unowned", "scalars.blood"))


def ownership(cli, root):
    cfg = project(root)
    out = root / "generated/zulu"
    configure(root, target("zulu"), target("alpha"))
    cli.call(root, "generate", SHARED)
    source = out / "scalars.blood"
    meta = out / INVENTORY
    contents, original = source.read_bytes(), meta.read_bytes()
    # Alpha has drift. Zulu's invalid ownership must override status 1 and
    # prevent alpha from publishing any partial update.
    (root / "generated/alpha/scalars.blood").unlink()

    def refused(*terms):
        for verb in ("check", "generate"):
            cli.call(root.parent, verb, SHARED, "--config", str(cfg), status=2, readonly=root.parent,
                     expect=("zulu", *terms))

    for raw in [b"{}", b"{", original.replace(b'"version":1', b'"version":1,"vers\\u0069on":1'),
                original.replace(b'"version":1', b'"version":2'),
                original.replace(b'"generator":1', b'"generator":5'),
                original.replace(b'"shared"', b'"full"'), original.replace(b'"zulu"', b'"alpha"'),
                original.replace(b"blake3:", b"other:"), original.replace(b"scalars.blood", b"../notes.blood"),
                original.replace(b"scalars.blood", b"/tmp/out"), original.replace(b"scalars.blood", b"notes.blood")]:
        meta.write_bytes(raw)
        refused(INVENTORY)
    saved = json.loads(original)
    saved["files"] *= 2
    meta.write_text(json.dumps(saved))
    refused(INVENTORY)
    meta.write_bytes(original)
    source.write_bytes(contents + b"// local edit\n")
    refused("edited", "scalars.blood")
    source.write_bytes(contents)
    meta.unlink()
    refused("unowned", "scalars.blood")
    meta.write_bytes(original)
    for path in (source, meta):
        other = root.parent / f"outside-{path.name}"
        path.rename(other)
        path.symlink_to(other)
        refused("symlink", path.name)
        path.unlink()
        other.rename(path)
    outside = root.parent / "other-project"
    out.rename(outside)
    out.symlink_to(outside, target_is_directory=True)
    refused("symlink")
    out.unlink()
    outside.rename(out)
    cli.call(root, "generate", SHARED)
    # Reject an edited obsolete file before staging any other target.
    schema = root / "schema.graphqls"
    schema.write_text("enum State { ON OFF } type Query { s: State! }")
    cli.call(root, "generate", SHARED)
    (out / "enums.blood").write_text("hand edited")
    schema.write_text("type Query { id: ID }")
    refused("edited", "enums.blood")


def batch_project(root):
    root.mkdir(parents=True)
    schema = root / "api.graphqls"
    schema.write_text("enum State { ON OFF } type Query { state: State! id: ID! }")
    configure(root, target("zulu", schema=["api.graphqls"]), target("alpha", schema=["api.graphqls"]))
    return schema


def rollback(cli, fault, root):
    schema = batch_project(root)
    out = root / "generated"
    fault.call(root, "check", SHARED, status=1, readonly=root)
    original = state(root, timestamps=False)
    for point in ("stage", "second", "inventory"):
        fault.call(root, "generate", SHARED, fault=point, status=2, expect=("zulu", "simulated"))
        require(state(root, timestamps=False) == original, f"{point}: initial rollback left paths")
    cli.call(root, "generate", SHARED)
    fault.call(root, "check", SHARED, readonly=root)
    fault.call(root, "generate", SHARED, readonly=root)
    (out / "alpha/notes.blood").write_text("user file")
    schema.write_text("input Patch { id: ID! } type Query { id: ID! name: String }")
    fault.call(root, "check", SHARED, status=1, readonly=root, expect=("surplus", "outdated", "missing"))
    original = state(root, timestamps=False)
    for point in ("stage", "second", "inventory"):
        fault.call(root.parent, "generate", SHARED, "--config", str(root / CONFIG), status=2, fault=point,
                   expect=("zulu", "simulated"))
        require(state(root, timestamps=False) == original, f"{point}: rollback left partial output")
    result = fault.call(root, "generate", SHARED, status=2, fault="rollback",
                        expect=("inventory failure", "rollback failed", "alpha", "scalars.blood", "original retained"))
    # Rehearse the documented recovery with the exact path printed by the CLI.
    detail = next(line for line in result.stderr.splitlines() if "original retained at " in line)
    backup = Path(detail.split("original retained at ", 1)[1])
    live = out / "alpha/scalars.blood"
    require(backup.parent.resolve() == (live.parent / ".blood-gql-stage").resolve(),
            "Reported recovery path outside the failed target")
    require(backup.read_bytes() == original["generated/alpha/scalars.blood"][1], "Lost recoverable original")
    live.replace(root / "failed-new-copy")
    backup.replace(live)
    backup.parent.rmdir()
    (root / "failed-new-copy").unlink()
    require(state(root, timestamps=False) == original, "Manual recovery failed to restore originals")
    cli.call(root, "generate", SHARED)
    fault.call(root, "check", SHARED, readonly=root, expect=("current",))


def recheck_and_cleanup(cli, fault, root):
    schema = batch_project(root)
    cli.call(root, "generate", SHARED)
    schema.write_text("type Query { title: String }")
    before = state(root, timestamps=False)
    fault.call(root, "generate", SHARED, fault="edit", status=2, expect=("alpha", "ownership changed"))
    changed = state(root, timestamps=False)
    key = "generated/alpha/scalars.blood"
    require(changed[key][1] == b"concurrent edit", "An edit during staging was lost")
    changed[key] = before[key]
    require(before == changed, "Other targets changed after a late conflict")
    (root / key).write_bytes(before[key][1])
    fault.call(root, "generate", SHARED, fault="cleanup", status=2,
               expect=("Publication succeeded", "cleanup failed"))
    cli.call(root, "check", SHARED, readonly=root, expect=("current",))


def verify_publication(dest, executables=None):
    copy_workspace(dest)
    shutil.copytree(ROOT / ".blood/pkgs", dest / ".blood/pkgs")
    if executables is None:
        executables = dest
        run(dest, "blood", "check")
        for mode in ("debug", "release"):
            build_cli(dest, dest / f"blood-gql-{mode}", mode)
    command = dest / "cmd/blood-gql"
    shutil.copytree(ROOT / "tests/codegen_faults", command, dirs_exist_ok=True)
    entry = command / "main.blood"
    require(entry.read_text().count("provide { Local }") == 1, "Missing publication service wiring")
    entry.write_text(entry.read_text().replace("provide { Local }", "provide { Faults }"))
    check_and_lint(dest, "Publication test provider")
    for mode in ("debug", "release"):
        fault_exe = dest / f"fault-{mode}"
        build_cli(dest, fault_exe, mode)
        cli, fault = Runner(executables / f"blood-gql-{mode}"), Runner(fault_exe)
        drift(cli, dest / mode / "drift")
        ownership(cli, dest / mode / "ownership")
        rollback(cli, fault, dest / mode / "rollback")
        recheck_and_cleanup(cli, fault, dest / mode / "edit")
        promotion(cli, dest / mode / "promotion")
        operation_drift(cli, dest / mode / "operation-drift")
        conflicts(cli, dest / mode / "conflicts")
        operation_rollback(cli, fault, dest / mode / "operation-rollback")
        dsl_promotion(cli, dest / mode / "dsl-promotion")
        dsl_conflicts(cli, dest / mode / "dsl-conflicts")
        dsl_rollback(cli, fault, dest / mode / "dsl-rollback")
        combined_publication(cli, fault, dest / mode / "combined")
        process_count("Publication", mode, cli.count + fault.count, 333)


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify_publication(Path(temp))

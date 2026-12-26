"""Build the example clients outside each runtime-only consumer."""

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, rejected, require, run
from cli import CONFIG, Runner, build_cli, target
from workspace import copy_workspace


def generate_examples(work, mode, executable=None, named_only=False):
    if executable is None:
        build = work / "tool"
        copy_workspace(build)
        shutil.copytree(ROOT / ".blood/pkgs", build / ".blood/pkgs")
        run(build, "blood", "check")
        executable = build / "blood-gql"
        build_cli(build, executable, mode)
    project = work / "inputs"
    project.mkdir(parents=True)
    for fixture in ("profile", "operations"):
        if named_only and fixture != "profile":
            continue
        for directory in ("schema", "operations"):
            shutil.copytree(ROOT / "tests/fixtures" / fixture / directory, project / fixture / directory)
    shutil.copyfile(ROOT / "examples" / CONFIG, project / CONFIG)
    cli = Runner(executable)
    flags = ("--target", "shop") if named_only else ()
    cli.call(project, "generate", *flags, expect=("shop full generated",))
    cli.call(project, "check", *flags, readonly=project, expect=("shop full current",))
    if not named_only:
        # Also link an operation against codecs defined in the downstream application.
        for directory in ("schema", "operations"):
            shutil.copytree(ROOT / "tests/fixtures/codegen" / directory, project / "local" / directory)
        local = target("fields", mode="operations", namespace="sample.fields",
                       schema=["local/schema/*.graphqls"],
                       documents=["local/operations/save.graphql", "local/operations/fragments/*.graphql"],
                       scalars={"DateTime": {"input": "Instant", "output": "DisplayTime",
                                             "encode": "write_date", "decode": "read_date"},
                                "Metadata": {"opaque": True}})
        (project / "local.json").write_text(json.dumps({"version": 1, "targets": [local]}))
        cli.call(project, "generate", "--config", "local.json", expect=("fields full generated",))
        cli.call(project, "check", "--config", "local.json", readonly=project, expect=("fields full current",))
    return project / "generated"


def require_example(generated, target, mode):
    names = {"shop": ("scalars", "operations/profile", "operations/profile_with_fragment"),
             "edits": ("scalars", "codecs", "inputs", "operations/health", "operations/update_user"),
             "fields": ("scalars", "codecs", "inputs", "enums", "operations/save")}
    for name in names[target]:
        path = generated / target / f"{name}.blood"
        require(path.is_file() and not path.is_symlink() and path.stat().st_size,
                f"Generated example {target} {mode}: missing {name}.blood")


def install_examples(app, mode, targets, generated=None):
    with TemporaryDirectory() as temp:
        if generated is None:
            generated = generate_examples(Path(temp), mode, named_only="edits" not in targets)
        for target in targets:
            require_example(generated, target, mode)
            dest = app / "generated" / target
            for source in (generated / target).rglob("*.blood"):
                copy = dest / source.relative_to(generated / target)
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, copy)
            # Exercise the missing-file check in the consumer staging directory.
            key = {"shop": "profile", "edits": "update_user", "fields": "save"}[target]
            path = dest / "operations" / f"{key}.blood"
            scratch = path.with_suffix(".missing")
            path.rename(scratch)
            with rejected(f"Generated example {target} {mode}: missing operations/{key}.blood"):
                require_example(dest.parent, target, mode)
            scratch.rename(path)
            require_example(dest.parent, target, mode)

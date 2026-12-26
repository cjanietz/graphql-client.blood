"""Generate example clients outside the applications that compile them."""

import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, rejected, require, run
from cli import CONFIG, Runner, build_cli, target
from workspace import copy_workspace


def generate_examples(work, mode, executable=None, profile_target=None):
    if executable is None:
        build = work / "tool"
        copy_workspace(build)
        shutil.copytree(ROOT / ".blood/pkgs", build / ".blood/pkgs")
        run(build, "blood", "check")
        executable = build / "blood-gql"
        build_cli(build, executable, mode)
    project = work / "inputs"
    project.mkdir(parents=True)
    for fixture in ("profile", "operations", "combined"):
        if profile_target and fixture != ("combined" if profile_target == "store" else "profile"):
            continue
        for directory in ("schema", "operations"):
            if profile_target == "catalog" and directory == "operations":
                continue
            shutil.copytree(ROOT / "tests/fixtures" / fixture / directory, project / fixture / directory)
    cli = Runner(executable)
    if not profile_target or profile_target == "store":
        for name in ("dates.graphqls", "dates.graphql"):
            shutil.copyfile(ROOT / "examples" / name, project / name)
    for config, names in ((CONFIG, ("shop", "edits")), ("selectors.json", ("catalog", "changes")),
                          ("combined.json", ("store",))):
        if profile_target and profile_target not in names:
            continue
        shutil.copyfile(ROOT / "examples" / config, project / config)
        flags = ("--config", config)
        if profile_target:
            flags += ("--target", profile_target)
            names = (profile_target,)
        cli.call(project, "generate", *flags, expect=tuple(f"{n} full generated" for n in names))
        cli.call(project, "check", *flags, readonly=project, expect=tuple(f"{n} full current" for n in names))
    if not profile_target:
        # Link both styles against codecs defined in the downstream application.
        for directory in ("schema", "operations"):
            shutil.copytree(ROOT / "tests/fixtures/codegen" / directory, project / "local" / directory)
        local = target("fields", mode="operations", namespace="sample.fields",
                       schema=["local/schema/*.graphqls"],
                       documents=["local/operations/save.graphql", "local/operations/fragments/*.graphql"],
                       scalars={"DateTime": {"input": "Instant", "output": "DisplayTime",
                                             "encode": "write_date", "decode": "read_date"},
                                "Metadata": {"opaque": True}})
        values = target("values", namespace="sample.values", schema=local["schema"],
                        scalars={**local["scalars"], "Unused": {"opaque": True}})
        (project / "local.json").write_text(json.dumps({"version": 1, "targets": [local, values]}))
        cli.call(project, "generate", "--config", "local.json",
                 expect=("fields full generated", "values full generated"))
        cli.call(project, "check", "--config", "local.json", readonly=project,
                 expect=("fields full current", "values full current"))
    return project / "generated"


def require_example(generated, target, mode):
    names = {"store": ("scalars", "inputs", "codecs", "operations/profile", "operations/profile_with_fragment",
                       "operations/update_user", "operations/seen", "dsl/api", "dsl/schema", "dsl/selections",
                       "dsl/query", "dsl/mutation", "dsl/user", "dsl/post", "fragments/user_fields"),
             "shop": ("scalars", "operations/profile", "operations/profile_with_fragment"),
             "edits": ("scalars", "codecs", "inputs", "operations/health", "operations/update_user"),
             "fields": ("scalars", "codecs", "inputs", "enums", "operations/save"),
             "catalog": ("scalars", "dsl/api", "dsl/schema", "dsl/query", "dsl/user", "dsl/post"),
             "changes": ("scalars", "codecs", "inputs", "dsl/api", "dsl/schema", "dsl/mutation", "dsl/user"),
             "values": ("scalars", "codecs", "inputs", "enums", "dsl/api", "dsl/schema", "dsl/item")}
    for name in names[target]:
        path = generated / target / f"{name}.blood"
        require(path.is_file() and not path.is_symlink() and path.stat().st_size,
                f"Generated example {target} {mode}: missing {name}.blood")


def install_examples(app, mode, targets, generated=None):
    with TemporaryDirectory() as temp:
        if generated is None:
            selected = targets[0] if targets in (("shop",), ("catalog",), ("store",)) else None
            generated = generate_examples(Path(temp), mode, profile_target=selected)
        for target in targets:
            require_example(generated, target, mode)
            dest = app / "generated" / target
            for source in (generated / target).rglob("*.blood"):
                copy = dest / source.relative_to(generated / target)
                copy.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, copy)
            if target == "store":
                shutil.copyfile(ROOT / "examples/combined-dates.blood.example", app / "store_dates.blood")
                for role, name in (("operations", "profile"), ("dsl", "api"), ("fragments", "user_fields")):
                    parked = dest / (role + ".missing")
                    (dest / role).rename(parked)
                    with rejected(f"Generated example {target} {mode}: missing {role}/{name}.blood"):
                        require_example(dest.parent, target, mode)
                    parked.rename(dest / role)
            # Exercise the missing-file check in the consumer staging directory.
            key = {"shop": "operations/profile", "edits": "operations/update_user",
                   "fields": "operations/save"}.get(target, "dsl/api")
            path = dest / f"{key}.blood"
            scratch = path.with_suffix(".missing")
            path.rename(scratch)
            with rejected(f"Generated example {target} {mode}: missing {key}.blood"):
                require_example(dest.parent, target, mode)
            scratch.rename(path)
            require_example(dest.parent, target, mode)

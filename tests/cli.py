"""Black-box checks for the offline command, including both output streams."""

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, offline_lock, rejected, require, required_suite, run
from codegen import configurations
from generated import PAIRS, files
from workspace import copy_workspace, runtime_workspace

SHARED = "--shared-only"
CONFIG = "graphql-client.json"
INVENTORY = ".blood-gql-files.json"


def state(root, timestamps=True):
    """Observe files, symlinks and empty directories without following links."""
    result = {}
    for item in [root, *root.rglob("*")]:
        meta = item.lstat()
        content = None
        if stat.S_ISLNK(meta.st_mode):
            content = os.readlink(item)
        elif stat.S_ISREG(meta.st_mode):
            content = item.read_bytes()
        result[str(item.relative_to(root))] = (
            meta.st_mode, content, (meta.st_mtime_ns, meta.st_ino) if timestamps else None)
    return result


def target(name="shop", **options):
    return dict({"name": name, "namespace": "sample", "mode": "dsl",
                 "schema": ["schema.graphqls"], "out": f"generated/{name}"}, **options)


def configure(root, *targets):
    path = root / CONFIG
    path.write_text(json.dumps({"version": 1, "targets": targets}))
    return path


def project(root):
    root.mkdir(parents=True)
    (root / "schema.graphqls").write_text("type Query { id: ID! }\n")
    return configure(root, target())


class Runner:
    def __init__(self, exe):
        self.exe = exe.absolute()
        self.count = 0

    def call(self, cwd, *args, status=0, readonly=None, expect=(), fault=None):
        before = state(readonly) if readonly else None
        environment = {"PATH": "", "HOME": str(cwd)}
        if fault is not None:
            environment["BLOOD_TEST_FAULT"] = fault
        # The executable must work without a compiler or other tools on PATH.
        result = subprocess.run([self.exe, *args], cwd=cwd, env=environment,
                                text=True, capture_output=True, timeout=30)
        note = f"{args}: status {result.returncode}\n{result.stdout}{result.stderr}"
        require(result.returncode == status, note)
        if readonly:
            require(state(readonly) == before, f"{note}\nunexpected filesystem changes")
        if status == 2:
            require(result.stderr, f"Missing error diagnostic for {args}")
        for value in expect:
            require(value in result.stdout + result.stderr, f"Missing {value!r} in {note}")
        self.count += 1
        return result


def command_checks(cli, root):
    config = project(root)
    for args in [(), ("publish",), ("generate", "--bogus"), ("check", SHARED, "--config"),
                 ("generate", SHARED, "--target"), ("check", "--config", "--target", "shop"),
                 ("check", SHARED, SHARED), ("generate", SHARED, "--target", "shop", "--target", "shop"),
                 ("generate", SHARED, "--config", CONFIG, "--config", CONFIG),
                 ("generate", SHARED, "--target", "unknown")]:
        cli.call(root, *args, status=2, readonly=root, expect=("usage",))
    (root / "q.graphql").write_text("query Q { id }")
    configure(root, target(mode="both", documents=["q.graphql"], out="generated/all"))
    cli.call(root, "check", status=1, readonly=root, expect=("full drift", "dsl/api.blood", "operations/q.blood"))
    cli.call(root, "generate", expect=("shop full generated",))
    for verb in ("generate", "check"):
        cli.call(root.parent, verb, "--config", str(config), "--target", "shop",
                 readonly=root, expect=("shop full current",))
    for other in ("generated/shop", "./generated//shop/", "generated/shop/child",
                  "generated", "GENERATED/Shop"):
        configure(root, target(), target("admin", out=other))
        cli.call(root, "generate", SHARED, "--target", "shop", status=2, readonly=root,
                 expect=("shop", "admin", "overlap"))
    for bad in [target(out=CONFIG), target(out="."), target(out="../escape"),
                target(out=str(root / "absolute")), target(out="schema.graphqls"),
                target(schema=["../outside"]), target(schema=["https://example.invalid/s"]),
                target(schema=["generated/shop/schema.graphqls"])]:
        configure(root, bad)
        cli.call(root, "generate", SHARED, status=2, readonly=root, expect=("shop",))
    (root / "existing").mkdir()
    (root / "alias").symlink_to("existing", target_is_directory=True)
    configure(root, target(out="existing"), target("admin", out="alias"))
    cli.call(root, "generate", SHARED, "--target", "shop", status=2, readonly=root, expect=("symlink",))
    configure(root, target(), target("admin", schema=["generated/shop/source"]))
    cli.call(root, "generate", SHARED, "--target", "shop", status=2, readonly=root, expect=("admin", "shop"))
    configure(root, target(), target("admin", schema=["generated"], out="admin"))
    cli.call(root, "generate", SHARED, "--target", "shop", status=2, readonly=root, expect=("admin", "shop"))
    configure(root, target())
    cli.call(root, "generate", SHARED, "--target", "shop", expect=("shop", "shared", "created"))
    cli.call(root.parent, "check", "--config", str(config), SHARED, expect=("shop", "shared"))
    cli.call(root, "check", SHARED, readonly=root, expect=("shop", "shared"))
    cli.call(root, "check", status=1, readonly=root, expect=("full drift", "dsl/api.blood"))


def discovery_checks(cli, root):
    root.mkdir(parents=True)
    shutil.copytree(ROOT / "tests/fixtures/profile/schema", root / "schema")
    docs = root / "operations"
    deep = docs / "nested" / "more"
    deep.mkdir(parents=True)
    (docs / "query.graphql").write_text("query Q { user(id: 1) { ...Name } }")
    (deep / "name.graphql").write_text("fragment Name on User { name }")
    (root / "generated/shop").mkdir(parents=True)
    (root / "generated/shop/ignored.graphql").write_text("not a document")
    shop = target(mode="operations", schema=["schema/*.graphqls"],
                  documents=["**/*.graphql", "operations/q*ry.graphql",
                             "operations/**/**/name.graphql", "operations/query.graphql"],
                  limits={"sources": 4})
    config = configure(root, shop, target("unused", schema=["not-here"]))
    args = ("generate", SHARED, "--config", str(config))
    cli.call(root.parent, *args, "--target", "shop", expect=("shop", "shared"))
    require(not (root / "generated/unused").exists(), "Unselected output was created")
    cli.call(root.parent, *args, status=2, readonly=root, expect=("unused", "missing"))
    for update, error in [
            ({"schema": ["schema/*"]}, "single JSON"),
            ({"schema": ["schema/missing*.graphqls"]}, "schema"),
            ({"documents": ["operations/unknown*.graphql"]}, "document"),
            ({"documents": ["schema/root.graphqls"]}, "same file"),
            ({"limits": {"sources": 3}}, "SOURCE_COUNT"),
            ({"limits": {"sourceBytes": 1}}, "SOURCE_BYTES")]:
        configure(root, {**shop, **update})
        cli.call(root.parent, *args, status=2, readonly=root, expect=("shop", error))
    configure(root, shop)
    outside = root.parent / "outside.graphql"
    outside.write_text("query Leak { __typename }")
    link = docs / "outside.graphql"
    link.symlink_to(outside)
    cli.call(root.parent, *args, status=2, readonly=root.parent, expect=("shop", "symlink"))
    link.unlink()
    link.symlink_to(root.parent, target_is_directory=True)
    cli.call(root.parent, *args, status=2, readonly=root.parent, expect=("symlink",))
    link.unlink()
    os.link(root / "schema/root.graphqls", docs / "other.graphql")
    cli.call(root.parent, *args, status=2, readonly=root, expect=("same file",))
    (docs / "other.graphql").unlink()
    # A root-level wildcard also has to match zero directories.
    (root / "root.graphql").write_text("query Root { missing }")
    configure(root, {**shop, "limits": {"sources": 5}})
    cli.call(root.parent, *args, status=2, readonly=root, expect=("root.graphql:1:", "UNKNOWN_FIELD"))
    (root / "root.graphql").unlink()
    shutil.rmtree(docs)
    configure(root, target(schema=["schema/introspection.json", "./schema/introspection.json", "schema/*.json"]))
    cli.call(root.parent, *args, expect=("shop", "shared"))


def diagnostic_checks(cli, root):
    config = project(root)
    op = root / "extra.graphql"
    op.write_text("query Fine { id }\nquery Broken { missing }\n# TOP_SECRET_DO_NOT_DISPLAY")
    alpha = target("alpha")
    zulu = target("zulu", documents=["extra.graphql"], mode="both")
    configure(root, zulu, alpha)
    args = ("generate", "--config", str(config), SHARED)
    bad = cli.call(root.parent, *args, status=2, readonly=root,
                   expect=("zulu", "error [UNKNOWN_FIELD]", "extra.graphql:2:", "related"))
    require("TOP_SECRET" not in bad.stdout + bad.stderr, "Diagnostic contains source text")
    op.write_text('query Invalid { id(arg: "TOP_SECRET") }')
    bad = cli.call(root.parent, *args, status=2, readonly=root, expect=("zulu", "extra.graphql:1:"))
    require("TOP_SECRET" not in bad.stdout + bad.stderr, "Diagnostic contains literal")
    op.write_text("query Fine { id }")
    good = cli.call(root.parent, *args, expect=("alpha", "zulu", "shared"))
    require(good.stdout.find("alpha") < good.stdout.find("zulu"), "Targets out of order")
    (root / "schema.graphqls").write_text('type Query { id: ID! @deprecated(reason: "TOP_SECRET") }')
    notice = cli.call(root.parent, "check", "--config", str(config), SHARED, readonly=root,
                      expect=("warning [DEPRECATED]", "Query.id", "extra.graphql:1:"))
    require("TOP_SECRET" not in notice.stdout + notice.stderr, "Diagnostic contains schema text")


def documented_examples(cli, root):
    for i, example in enumerate(configurations()):
        project_dir = root / str(i)
        shutil.copytree(ROOT / "tests/fixtures/profile", project_dir)
        config = project_dir / CONFIG
        config.write_text(example)
        targets = json.loads(example)["targets"]
        for item in targets:
            args = ("--config", str(config), "--target", item["name"], SHARED)
            cli.call(root, "check", *args, status=1, readonly=project_dir, expect=("missing",))
            cli.call(root, "generate", *args, expect=(item["name"], item["out"], "shared"))
            cli.call(root, "check", *args, readonly=project_dir, expect=("current",))
            if item["mode"] == "dsl":
                cli.call(root, "check", *args[:-1], status=1, readonly=project_dir, expect=("dsl/api.blood",))
                cli.call(root, "generate", *args[:-1], expect=("full generated",))
                cli.call(root, "check", *args[:-1], readonly=project_dir, expect=("full current",))
        cli.call(project_dir, "check", SHARED, readonly=project_dir, expect=("current",))


def direct_parity(cli, root, direct):
    shutil.copytree(ROOT / "tests/fixtures/codegen", root)
    for sdl, saved in PAIRS:
        for label in (sdl, saved):
            entry = target(mode=sdl, out=f"generated/{label}",
                           schema=["schema/*.graphqls" if label == sdl else "schema/introspection.json"],
                           documents=[] if sdl == "dsl" else ["operations/**/*.graphql"],
                           scalars={"DateTime": {"input": "Instant", "output": "DisplayTime",
                                                "encode": "write_date", "decode": "read_date"},
                                    "Metadata": {"opaque": True}, "Unused": {"opaque": True}})
            path = configure(root, entry)
            cli.call(root.parent, "generate", SHARED, "--config", str(path))
            require(files(root / entry["out"]) == files(direct / label), f"{label}: CLI differs from library")
            cli.call(root, "check", SHARED, readonly=root)


def nested_package(cli, root, mode):
    """Compile the CLI's actual output in a nested, dotted namespace."""
    app = runtime_workspace(root)
    app.mkdir()
    (app / "package.blood").write_text(
        'Package { name: "sample", caps: [], deps: [Dep { name: "graphql_client", caps: [] }] }\n')
    (app / "app.blood").write_text('''namespace sample
pub struct Instant { text: str }
pub fn send_date(input: Instant) -> Option<std.json.Value> { .Some(.Str { value: input.text.clone() }) }
pub fn read_date(data: std.json.Value) -> Option<Instant> {
    let .Some(s) = data.as_str() else { return .None }
    .Some(.{ text: move s })
}
test "nested generated types" {
    let value = sample.shop.Patch { date: .{ text: "today" } }
    let encoded = sample.shop.encode_patch(value)?
    assert sample.shop.decode_date(encoded.get("date")?)?.text == "today"
}
''')
    schema = root / "schema.graphqls"
    schema.write_text("scalar Date type Query { date: Date } input Patch { date: Date! self: String loop: Int }")
    configure(root, target(out="sample/generated", namespace="sample.shop", scalars={
        "Date": {"input": "sample.Instant", "output": "sample.Instant",
                 "encode": "sample.send_date", "decode": "sample.read_date"}}))
    cli.call(root, "generate", SHARED)
    run(root, "blood", "check")
    required_suite(root, "Dotted namespace", mode, "sample.nested generated types", 1)
    schema.write_text("type Query { loop: Query }")
    cli.call(root, "generate", SHARED, expect=("removed",))
    out = app / "generated"
    require(not files(out) and json.loads((out / INVENTORY).read_text())["files"] == [],
            "Empty generation must own only the inventory")
    cli.call(root, "check", SHARED, readonly=root, expect=("current",))


def build_cli(directory, output, mode):
    flag = "--release" if mode == "release" else "--dev"
    run(directory, "blood", "--frozen", "build", "blood_gql.main", flag, "-o", str(output))
    require(output.is_file(), f"Missing {mode} executable")


def process_count(name, mode, count, minimum):
    def check(value):
        require(value >= minimum > 0, f"{name} {mode}: missing process checks")

    check(count)
    with rejected(f"{name} {mode}: missing process checks"):
        check(0)
    print(f"{name} {mode}: {count} process checks passed", flush=True)


def operation_checks(cli, root, direct):
    from operations import sources

    for label, fixture in (("profile", "profile"), ("updates", "operations")):
        app = root / label
        shutil.copytree(ROOT / "tests/fixtures" / fixture, app)
        out = app / "generated/shop"
        shop = target(mode="operations", namespace="sample.shop", schema=["schema/*.graphqls"],
                      documents=["operations/**/*.graphql"])
        config = configure(app, shop)
        args = ("--config", str(config))
        cli.call(root, "check", *args, status=1, readonly=app, expect=("shop full drift", "operations/"))
        cli.call(root, "generate", *args, expect=("shop full generated", "operations/"))
        cli.call(root, "check", *args, readonly=app, expect=("shop full current",))
        current = sources(out)
        require(current and any(p.startswith("operations/") for p in current), "Missing operation sources")
        if direct:
            require(current == sources(direct / label), f"{label}: CLI differs from library")
        for path in (app / "operations").rglob("*.graphql"):
            path.write_bytes(path.read_text().replace("\n", "\r\n").encode())
        (app / "schema/extra.graphqls").write_text("extend type User { birthday: String }\n")
        cli.call(root, "check", *args, readonly=app, expect=("shop full current",))
        configure(app, dict(shop, schema=["schema/introspection.json"]))
        for path in (app / "schema").glob("*.graphqls"):
            path.unlink()
        cli.call(root, "check", *args, readonly=app, expect=("shop full current",))
        cli.call(root, "generate", *args, readonly=app, expect=("shop full current",))
        if direct:
            require(current == sources(direct / (label + "_json")), f"{label}: snapshot differs from library")

    later = target("later", mode="both", schema=["schema/introspection.json"],
                   documents=["operations/**/*.graphql"])
    configure(app, dict(shop, schema=["schema/introspection.json"]), later)
    for verb in ("generate", "check"):
        cli.call(root, verb, *args, "--target", "shop", readonly=app, expect=("shop full current",))
    cli.call(root, "check", *args, status=1, readonly=app, expect=("later full drift", "shop full current"))
    cli.call(root, "generate", *args, SHARED, "--target", "later", expect=("later shared",))
    cli.call(root, "check", *args, SHARED, readonly=app, expect=("later shared current", "shop shared current"))
    cli.call(root, "generate", *args, expect=("later full generated", "shop full current"))
    cli.call(root, "check", *args, readonly=app, expect=("later full current", "shop full current"))


def last_good_operations(cli, root, mode):
    """A later invalid query must leave the entire previous runtime consumer usable."""
    app = runtime_workspace(root)
    app.mkdir()
    (app / "package.blood").write_text(
        'Package { name: "sample", caps: [], deps: [Dep { name: "graphql_client", caps: [] }] }\n')
    for example in ("named", "mutation"):
        shutil.copyfile(ROOT / "examples" / f"{example}.blood.example", app / f"{example}_tests.blood")
    for fixture in ("profile", "operations"):
        for directory in ("schema", "operations"):
            shutil.copytree(ROOT / "tests/fixtures" / fixture / directory, app / fixture / directory)
    config = app / CONFIG
    shutil.copyfile(ROOT / "examples" / CONFIG, config)
    cli.call(app, "generate", expect=("shop full generated", "edits full generated"))
    cli.call(app, "check", readonly=app, expect=("shop full current", "edits full current"))
    run(root, "blood", "pkg", "lock", "--offline")
    run(root, "blood", "check")
    lock = root / "package.lock"
    original = lock.read_bytes()

    # The first target has changed. A new, invalid sibling in the second
    # target must prevent updating even the previously validated target.
    (app / "operations/operations/health.graphql").write_text("query Health { ok: health }")
    (app / "profile/operations/z_broken.graphql").write_text("query ZBroken { missing }")
    for action in ("check", "generate"):
        cli.call(app, action, status=2, readonly=app, expect=("shop", "z_broken.graphql:1:", "UNKNOWN_FIELD"))
    config.unlink()
    for fixture in ("profile", "operations"):
        shutil.rmtree(app / fixture)
    shutil.rmtree(root / ".blood")
    require(not offline_lock(root), f"Last good consumer {mode}: unexpected external dependencies")
    run(root, "blood", "check")
    for name in ("named", "mutation"):
        required_suite(root, f"Last good {name}", mode, f"sample.{name} example", 1)
    require(lock.read_bytes() == original, f"Last good consumer {mode}: lockfile changed")


def verify_cli(dest, direct=None, operations=None, selectors=None, combined=None):
    from combined_publication import combined_checks
    from dsl_publication import dsl_checks, last_good_selectors
    copy_workspace(dest)
    shutil.copytree(ROOT / ".blood/pkgs", dest / ".blood/pkgs")
    run(dest, "blood", "check")
    for mode in ("debug", "release"):
        required_suite(dest, "CLI inventory", mode, "blood_gql.cli ", 7)
        exe = dest / f"blood-gql-{mode}"
        build_cli(dest, exe, mode)
        runner = Runner(exe)
        command_checks(runner, dest / mode / "args")
        discovery_checks(runner, dest / mode / "discovery")
        diagnostic_checks(runner, dest / mode / "diagnostics")
        documented_examples(runner, dest / mode / "examples")
        nested_package(runner, dest / mode / "nested", mode)
        operation_checks(runner, dest / mode / "operations", operations)
        dsl_checks(runner, dest / mode / "selectors", selectors)
        combined_checks(runner, dest / mode / "combined", combined)
        last_good_operations(runner, dest / mode / "last-good", mode)
        last_good_selectors(runner, dest / mode / "last-good-selectors", mode)
        if direct:
            direct_parity(runner, dest / mode / "parity", direct)
        process_count("CLI", mode, runner.count, 163 if direct else 151)


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify_cli(Path(temp))

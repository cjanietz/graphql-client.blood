"""Check both APIs in one generated tree, using standalone operations as controls."""

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, check_and_lint, require, required_suite, run
from codegen import fixture_sources
from consumers import compile_control, operation_consumer
from dsl_apps import examples
from operations import sources
from reference import stage_corpus, verify_corpus
from workspace import copy_workspace, dsl_workspace

LABELS = ("control", "control_json", "both", "both_json", "shared", "names",
          "diamond", "nodes", "literal", "admin")
OPERATIONS = {f"operations/{name}.blood" for name in ("profile", "profile_with_fragment", "health", "update_user")}
CONTROL = ROOT / "tests/combined/control.blood"


def instrument(generator):
    """Count the primary input passes on a disposable copy without host grants."""
    for name, anchor, prefix in [
            ("diagnostics", "struct Log {", "struct Log {\n    loads: u64 = 0\n    validations: u64 = 0"),
            ("loading", "fn load_schema(", None),
            ("operations", "let doc = match move graphql.validate.document_with(",
             "log.validations += 1\n    let doc = match move graphql.validate.document_with("),
            ("generate", ".Ok(.{ files: move files, notices:",
             "if t.mode == .Both { assert log.loads == 1 && log.validations == 1 }\n"
             "        .Ok(.{ files: move files, notices:")]:
        path = generator / (name + ".blood")
        text = path.read_text()
        require(text.count(anchor) == 1, f"Missing primary pass counter in {name}")
        if prefix is None:
            pos = text.index(" {\n", text.index(anchor)) + 3
            text = text[:pos] + "    log.loads += 1\n" + text[pos:]
        else:
            text = text.replace(anchor, prefix)
        path.write_text(text)


def stage_combined(work):
    copy_workspace(work)
    shutil.copytree(ROOT / ".blood/pkgs", work / ".blood/pkgs")
    generator = work / "pkg/codegen"
    instrument(generator)
    shutil.copytree(ROOT / "tests/combined_internal", generator, dirs_exist_ok=True)
    (generator / "fixtures.blood").write_text(fixture_sources(("combined", "codegen")))
    shutil.copytree(ROOT / "tests/combined_export", work / "pkg/combined_export")
    stage_corpus(work)
    for label in LABELS:
        for role in ("operations", "dsl", "fragments"):
            (work / "direct" / label / role).mkdir(parents=True)


def consumer(work, generated, caller):
    app = dsl_workspace(work)
    shutil.copytree(generated, app / "shop/generated")
    (app / "package.blood").write_text(
        'Package { name: "sample", caps: [], deps: [Dep { name: "graphql_client", caps: [] }, '
        'Dep { name: "graphql_client_dsl", caps: [] }] }\n')
    (app / "lib.blood").write_text(caller)
    run(work, "blood", "pkg", "lock", "--offline")
    return app


def compare_trees(direct, files):
    both = sources(direct / "both")
    require(both == sources(direct / "both_json"), "Combined SDL and snapshot disagree")
    require({p: v for p, v in both.items() if "/" not in p} == sources(direct / "shared"),
            "Subset must reproduce every shared byte")
    require(all(both.get(p) == files[p] for p in OPERATIONS), "File operation changed in combined mode")
    require(b"pub struct ProfileData_" in both["inputs.blood"] and b"pub struct Patch_" in both["inputs.blood"],
            "Schema-wide collisions took an operation's name")
    paths = sources(direct / "names")
    require(len(paths) == len({p.lower() for p in paths}) and
            all(len(Path(p).name.encode()) <= 255 for p in paths), "Non-portable path")
    require(sum(p.startswith("operations/a_b") for p in paths) == 2 and
            any(p.startswith("operations/op_") for p in paths), "Collision probes did not run")


def fragment_controls(app):
    direct = 'u.spread_user_fields(.{ first: 3 })'
    good = ('namespace sample\ntest "probe" { let api = shop.Api.new()?\n'
            '    let _ = api.query("Ok") { q => q.user(.{ id: "42" }) { u => ' + direct + ' } }?\n}\n')
    for invalid, reason in [
            ('u.posts(.{ first: 2 }) { p => p.spread_user_fields(.{ first: 3 }) }',
             "dot_call: spread_user_fields (sample.probe)"),
            ('u.spread_user_fields(.{})', "missing_struct_field: first"),
            ('u.spread_user_fields(.{ first: "3" })', "type_mismatch: expected `i32`, found `str`")]:
        compile_control(app, None, good, good.replace(direct, invalid), reason)
    both = ('namespace sample\nfn probe(a: shop.UserFields, b: admin.UserFields) {\n'
            '    let _ = shop.select2(a.name(), a.spread_user_fields(.{ first: 3 }))\n}\n')
    compile_control(app, None, both, both.replace("a.spread_", "b.spread_"), "type_mismatch (sample.probe)")


def fragment_consumers(work, direct):
    caller = (ROOT / "tests/combined/fragments.blood").read_text() + examples("combined", 2)
    app = consumer(work, direct / "both", caller)
    for name in ("diamond", "nodes", "literal", "admin"):
        shutil.copytree(direct / name, app / name / "generated")
    shutil.copyfile(ROOT / "tests/combined/literals.blood", app / "literal/literals.blood")
    fragment_controls(app)
    check_and_lint(work, "Combined fragment consumer")
    for mode in ("debug", "release"):
        required_suite(work, "Combined fragment consumer", mode, "sample.", 11)


def verify_combined(work):
    stage_combined(work)
    check_and_lint(work, "Combined generation")
    direct = work / "direct"
    previous = None
    for mode in ("debug", "release"):
        required_suite(work, "Combined planning", mode, "graphql_client_codegen.combined ", 12)
        required_suite(work, "Combined export", mode, "combined_export.", 2)
        verify_corpus(work, mode)
        files = sources(direct / "control")
        require(set(files) == OPERATIONS | {"inputs.blood", "codecs.blood", "scalars.blood"},
                f"Unexpected control paths {sorted(files)}")
        require(files == sources(direct / "control_json"), "Standalone SDL and snapshot disagree")
        compare_trees(direct, files)
        current = sources(direct)
        if previous is None:
            previous = current
            for path in current:
                (direct / path).unlink()
        else:
            require(previous == current, "Build mode changed combined output")
    fragment_consumers(work / "fragments", direct)
    with operation_consumer(work / "control", files, CONTROL.read_text()) as (app, env):
        check_and_lint(app, "Combined control")
        for mode in ("debug", "release"):
            required_suite(app, "Combined control", mode, "sample.combined control ", 1, env)
    check = work / "names"
    app = consumer(check, direct / "names", CONTROL.read_text())
    check_and_lint(check, "Unchanged operation caller")
    for mode in ("debug", "release"):
        required_suite(check, "Combined collision control", mode, "sample.combined control ", 1)
    (app / "preview.blood").write_text((ROOT / "tests/combined/preview.blood").read_text())
    good = "namespace sample\nfn probe(move v: shop.ProfileData) -> Option<shop.ProfileUser> { v.user }\n"
    compile_control(app, None, good, good.replace("v.user", "v.preview"), "unknown_field: no `preview` field")
    run(check, "blood", "check")
    for mode in ("debug", "release"):
        required_suite(check, "Schema branch", mode, "sample.combined preview ", 1)


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify_combined(Path(temp))

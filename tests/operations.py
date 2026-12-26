"""Generate named operations and compile the nested files without GraphQL tooling."""

import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, check_and_lint, require, required_suite
from codegen import fixture_sources, literal
from consumers import compile_control, operation_consumer
from reference import PROFILE, expected
from workspace import copy_workspace

PAIRS = (("profile", "profile_json"), ("updates", "updates_json"))
OTHER = ("bindings", "results", "animals")


def sources(root):
    return {f.relative_to(root).as_posix(): f.read_bytes() for f in root.rglob("*.blood")}


def stage_operations(dest):
    copy_workspace(dest)
    shutil.copytree(ROOT / ".blood/pkgs", dest / ".blood/pkgs")
    generator = dest / "pkg/codegen"
    shutil.copytree(ROOT / "tests/operations_internal", generator, dirs_exist_ok=True)
    (generator / "fixtures.blood").write_text(fixture_sources(("profile", "operations", "codegen", "abstract")))
    shutil.copytree(ROOT / "tests/operations_export", dest / "pkg/operation_export")
    for pair in (*PAIRS, OTHER):
        for label in pair:
            (dest / "direct" / label / "operations").mkdir(parents=True)


def example(name):
    doc = (ROOT / "pkg/codegen/README.md").read_text()
    blocks = re.findall(r"^```blood\n(.*?)^```$", doc, re.M | re.S)
    matches = [b for b in blocks if b.startswith(f'test "operation consumer example {name}"')]
    require(len(matches) == 1, f"Missing generated example {name}")
    return "\n" + matches[0]


def verify_operation_consumer(work, direct):
    files = sources(direct / "profile")
    require(set(files) == {"scalars.blood", "operations/profile.blood", "operations/profile_with_fragment.blood"},
            "Missing generated Profile sources")
    require(sum(s.count(b"pub struct ConversionError") for s in files.values()) == 1,
            "Shared declarations must appear exactly once")
    request, digest, _ = expected(PROFILE / "expected")
    inline = (ROOT / "tests/operations/profile_tests.blood").read_text() + example("Profile")
    inline = inline.replace("EXPECTED_REQUEST", literal(json.dumps(request, separators=(",", ":"))))
    inline = inline.replace("EXPECTED_DIGEST", literal(digest))
    with operation_consumer(work, files, inline) as (app, env):
        good = "namespace sample\nfn probe(move u: shop.ProfileUser) -> Option<str> { u.label }\n"
        for field in ("nickname", "birthday"):
            compile_control(app, env, good, good.replace("u.label", "u." + field),
                            f"unknown_field: no `{field}` field on sample.shop.ProfileUser")
        compile_control(app, env, good, good.replace("shop.ProfileUser", "sample.shop.Missing"),
                        "unbound_name: sample.shop.Missing")
        typed = '''namespace sample
test "probe" {
    let op = shop.profile(.{ id: "42", first: 3 })?
    let reply = graphql_client.decode_response(op,graphql_client.RawReply.json("{}"))?
    let data: shop.ProfileData = graphql_client.require_data(reply)?.to_owned()
}'''
        compile_control(app, env, typed, typed.replace("shop.ProfileData", "shop.ProfileWithFragmentData"),
                        "type_mismatch: expected `sample.shop.ProfileWithFragmentData`, found `sample.shop.ProfileData`")
        for error, bad in [
                ("missing_struct_field: id", "first: 3"),
                ("missing_struct_field: first", 'id: "42"'),
                ("type_mismatch: expected `str`, found `u64`", "id: 42, first: 3"),
                ("extra_struct_field: extra", 'id: "42", first: 3, extra: true')]:
            compile_control(app, env, typed, typed.replace('id: "42", first: 3', bad), error)
        check_and_lint(app, "Operation consumer")
        for mode in ("debug", "release"):
            required_suite(app, "Operation consumer", mode, "sample.operation consumer ", 8, env)


def verify_mutations(work, direct):
    files = sources(direct / "updates")
    inline = (ROOT / "tests/operations/update_tests.blood").read_text()
    snippet = example("UpdateUser")
    marker = "assert graphql_client.RecordingLog.request_count() == 1"
    require(marker in snippet, "UpdateUser example must observe dispatch")
    inline += snippet.replace(marker, marker + "\n        assert graphql_client.RecordingLog.requests()[0].variables() == std.json.Value.parse(EXPECTED_UPDATE_VARIABLES)?")
    for label in ("health", "update"):
        wire = json.loads((ROOT / "tests/fixtures/operations/expected" / f"{label}.json").read_text())
        for key, value in wire.items():
            inline = inline.replace(f"EXPECTED_{label.upper()}_{key.upper()}",
                                    literal(json.dumps(value, separators=(",", ":"))))
    with operation_consumer(work, files, inline) as (app, env):
        test = '''namespace sample
test "probe" { let _ = shop.update_user(.{ patch: .{ id: "42" }, notify: .Value(false) })? }'''
        compile_control(app, env, test, test.replace(".Value(false)", ".Null"),
                        "no variant `Null` on graphql_client.Defaulted")
        check_and_lint(app, "Mutation consumer")
        for mode in ("debug", "release"):
            required_suite(app, "Mutation consumer", mode, "sample.mutation ", 3, env)
            required_suite(app, "Mutation example", mode, "sample.operation consumer example UpdateUser", 1, env)


def verify_bindings(work, direct):
    files = sources(direct / "bindings")
    inline = (ROOT / "tests/operations/binding_tests.blood").read_text()
    with operation_consumer(work, files, inline) as (app, env):
        codecs = (ROOT / "tests/generated/app.blood").read_text()
        # Deliberately use the preferred names of both generated helpers.
        codecs = codecs.replace("_date(", "_date_time(")
        (app / "codecs.blood").write_text(codecs.replace("namespace sample", "namespace sample.shop"))
        test = """namespace sample
fn probe(move v: shop.BindVariables) -> shop.BindVariables {
    v.values = [[.None]]
    move v
}"""
        compile_control(app, env, test, test.replace("[[.None]]", "[.None]"), ".None is not a variant")
        compile_control(app, env, test, test.replace("[[.None]]", "[[.Omit]]"), "no variant `Omit` on std.Option")
        check_and_lint(app, "Binding consumer")
        for mode in ("debug", "release"):
            required_suite(app, "Binding consumer", mode, "sample.binding consumer ", 4, env)


def verify_results(work, direct):
    files = sources(direct / "results")
    inline = (ROOT / "tests/operations/result_tests.blood").read_text() + example("Conditional")
    with operation_consumer(work, files, inline) as (app, env):
        for name, result, field, absent in (("Names", "str", "name", "nickname"),
                                            ("Labels", "Option<str>", "nickname", "name")):
            good = f"namespace sample\nfn probe(move u: shop.{name}User) -> {result} {{ u.{field} }}\n"
            compile_control(app, env, good, good.replace("u." + field, "u." + absent),
                            f"unknown_field: no `{absent}` field")
        check_and_lint(app, "Result consumer")
        for mode in ("debug", "release"):
            required_suite(app, "Result consumer", mode, "sample.result consumer ", 8, env)
            required_suite(app, "Conditional example", mode, "sample.operation consumer example Conditional", 1, env)


def verify_abstract(work, direct):
    files = sources(direct / "animals")
    inline = (ROOT / "tests/operations/abstract_tests.blood").read_text() + example("Animals")
    with operation_consumer(work, files, inline) as (app, env):
        for typ, good, hidden in (("AutoPetsItemDog", "sound", "gql_type"),
                                  ("AnimalsNodesItemUnknown", "kind", "display")):
            probe = f"namespace sample\nfn probe(move v: shop.{typ}) -> str {{ v.{good} }}\n"
            compile_control(app, env, probe, probe.replace("v." + good, "v." + hidden),
                            f"unknown_field: no `{hidden}` field")
        check_and_lint(app, "Abstract consumer")
        for mode in ("debug", "release"):
            required_suite(app, "Abstract consumer", mode, "sample.abstract consumer ", 5, env)
            required_suite(app, "Abstract example", mode, "sample.operation consumer example Animals", 1, env)


def verify_operations(dest):
    stage_operations(dest)
    check_and_lint(dest, "Operation generation")
    previous = None
    for mode in ("debug", "release"):
        required_suite(dest, "Operation generation", mode, "graphql_client_codegen.operations ", 17)
        required_suite(dest, "Operation source export", mode, "operation_export.", 1)
        for label, saved in PAIRS:
            current = sources(dest / "direct" / label)
            require(current and current == sources(dest / "direct" / saved),
                    f"Operation generation {mode}: {label} SDL and snapshot differ")
        generated = sources(dest / "direct")
        if previous is None:
            previous = generated
            for path in generated:
                (dest / "direct" / path).unlink()
        else:
            require(generated == previous, "Operation generation: debug and release files differ")
    verify_operation_consumer(dest / "downstream", dest / "direct")
    verify_mutations(dest / "mutations", dest / "direct")
    verify_bindings(dest / "bindings", dest / "direct")
    verify_results(dest / "results", dest / "direct")
    verify_abstract(dest / "abstract", dest / "direct")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify_operations(Path(temp))

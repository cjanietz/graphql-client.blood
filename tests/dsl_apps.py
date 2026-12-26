"""Compile generated APIs at their real nested paths, away from generator inputs."""

import os
import re
import shutil
from pathlib import Path

from checks import ROOT, check_and_lint, offline_lock, require, required_suite, run
from consumers import check_deps, compile_control, install, snapshot
from workspace import dsl_workspace

CASES = ROOT / "tests/dsl_generated"
SUITES = {"profile": 9, "profile_json": 9, "models": 12, "models_json": 12,
          "bindings": 4, "writes": 2, "updates": 1, "updates_json": 1, "defaults": 2}


def examples(label, expected):
    docs = (ROOT / "pkg/dsl/README.md").read_text()
    blocks = re.findall(r"^```blood\n(.*?)^```$", docs, re.M | re.S)
    selected = [s for s in blocks if s.startswith(f'test "dsl {label} example ')]
    require(len(selected) == expected, f"DSL {label}: missing documentation example")
    if label == "models":
        anchor = "        let body = if enabled"
        require(anchor in selected[0], "Missing interface example validation site")
        selected[0] = selected[0].replace(anchor, "        check_interface(op.request(),enabled)?\n" + anchor)
    return "\n" + "\n".join(selected)


def controls(app, env, label):
    def pair(valid, invalid, reason, operation="query"):
        prefix = 'namespace sample\ntest "probe" { let api = shop.Api.new()?\n    let _ = api.'
        code = prefix + operation + '("Test") { q => ' + valid + ' }?\n}\n'
        compile_control(app, env, code, code.replace(valid, invalid), reason)

    if label == "models":
        one = "q.viewer { u => u.name() }"
        pair(one, "q.missing()", "dot_call: missing (sample.probe)")
        pair(one, "q.viewer()", "argument_arity_mismatch")
        pair("q.matrix()", "q.matrix { c => c.id() }", "unsupported closure")
        dog = "q.pets { p => p.on_dog { d => d.bark() } }"
        pair(dog, "q.pets { p => p.bark() }", "dot_call: bark (sample.probe)")
        pair(dog, dog.replace("on_dog", "on_cat"), "dot_call: bark (sample.probe)")
        tag = 'q.strict().with_directive(shop.at_tag(.{ label: "ok" }))'
        pair(tag, tag.replace('"ok"', "1"), "type_mismatch: expected `str`, found `u64`")
        pair(tag, "q.strict().with_directive(shop.at_owner())", "unbound_name: shop.at_owner")
        for method in ("mutation", "subscription"):
            valid = 'namespace sample\ntest "probe" { let api = shop.Api.new()?\n    let _ = api.query("Ok") { q => q.matrix() }?\n}\n'
            compile_control(app, env, valid, valid.replace("api.query", "api." + method),
                            f"no method `.{method}` on `sample.shop.Api`")
        lookup = 'q.lookup(.{ id: "42" }) { u => u.name() }'
        for args, reason in [
                ("", "missing_struct_field: id"),
                ("id: 42", "type_mismatch: expected `str`, found `u64`"),
                ('id: "42", extra: true', "extra_struct_field: extra"),
                ('id: "42", notify: .Null', "no variant `Null` on graphql_client.Defaulted")]:
            pair(lookup, lookup.replace('id: "42"', args), reason)
        bound = 'q.lookup_bound(.{ id: .Variable(shop.id_variable("v","42")) }) { u => u.name() }'
        pair(bound, bound.replace('id_variable("v","42")', 'string_nullable_variable("v",.Some("42"))'),
             "type_mismatch (sample.probe)")
    if label == "writes":
        pair("q.health()", "q.save()", "dot_call: save (sample.probe)")
        pair("q.save()", "q.health()", "dot_call: health (sample.probe)", "mutation")
    if label == "bindings":
        good = 'q.send(.{user_id:"42",by:.Id("1"),date:.{epoch:3},patch:.{id:"42"},values:[[.None]]}) { i => i.id() }'
        pair(good, good.replace("[[.None]]", "[.None]"), ".None is not a variant", "mutation")
        good = 'q.save(.{patch:.{id:"42",state:.Value(.On)}}) { i => i.id() }'
        pair(good, good.replace(".On", ".Missing"), "no variant `Missing` on sample.shop.StateInput", "mutation")


def tamper(app, env, schema):
    original = schema.read_text()
    test = app / "lib.blood"
    good = test.read_text()
    test.write_text('''namespace sample
test "dsl defaults tampered" {
    assert (try shop.Api.new()) is .Err(e) && e.stage == .SchemaLiterals
}
''')
    for before, after in [("token: Token =", "token: Other ="), ("token: Token =", "changed: Token ="),
                          ("approved", "revoked")]:
        require(before in original, "Missing generated custom literal")
        schema.write_text(original.replace(before, after, 1))
        run(app, "blood", "check", env=env)
        for mode in ("debug", "release"):
            required_suite(app, "DSL literal " + after, mode, "sample.dsl defaults tampered", 1, env)
    schema.write_text(original)
    test.write_text(good)


def instrument(work, generated, extra=""):
    """Count actual compiler/printer calls in a disposable, grant-free workspace."""
    app = dsl_workspace(work)
    shutil.copytree(generated, app / "shop/generated")
    (app / "package.blood").write_text(
        'Package { name: "sample", caps: [], deps: [Dep { name: "graphql_client_dsl", caps: [] }] }\n')
    (app / "counts_tests.blood").write_text((CASES / "counts_tests.blood").read_text() + extra)
    dsl = work / "pkg/dsl"
    shutil.copyfile(CASES / "counts.blood", dsl / "counts.blood")
    for path, anchor, flag in [(dsl / "schema.blood", "let owner = match move graphql.schema.compile(", "false"),
                               (dsl / "finalize.blood", "let document = match move graphql.print.operation(", "true")]:
        text = path.read_text()
        require(text.count(anchor) == 1, f"DSL count site changed in {path.name}")
        text = text.replace(anchor, f"Counter.record({flag})\n    " + anchor)
        for signature in ("-> Schema fails", "-> (graphql_client.Request,Inspection) fails",
                          "-> graphql_client.Operation<T,RootReader<R>> fails"):
            text = text.replace(signature, signature.replace(" fails", " needs { Counter } fails"))
        path.write_text(text)
    for name in ("schema", "api"):
        path = app / "shop/generated/dsl" / (name + ".blood")
        text = path.read_text().replace(" fails {", " needs { graphql_client_dsl.Counter } fails {")
        path.write_text(text)
    run(work, "blood", "pkg", "lock", "--offline")
    run(work, "blood", "check")
    for mode in ("debug", "release"):
        required_suite(work, "DSL compiler counts", mode, "sample.dsl instrumentation ", 1 + bool(extra))


def verify_dsl_apps(work, direct):
    env = dict(os.environ, BLOOD_PKG_ALLOW_LOCAL="1")
    url, revision = snapshot(work / "packages")
    app = work / "app"
    install(app, "dsl", url, revision, env)
    lock = (app / "package.lock").read_bytes()
    for label, minimum in SUITES.items():
        name = label.removesuffix("_json")
        target = app / "shop/generated"
        shutil.copytree(direct / label, target)
        source = (CASES / f"{name}_tests.blood").read_text()
        if name == "profile":
            source += examples(name, 2)
            minimum += 2
        if name in ("models", "updates"):
            source += examples(name, 1)
            minimum += 1
        if name in ("models", "profile"):
            shutil.copyfile(CASES / "validate.blood", target / "validate.blood")
        (app / "lib.blood").write_text(source)
        if label == "bindings":
            codecs = (ROOT / "tests/generated/app.blood").read_text()
            (target / "local.blood").write_text(codecs.replace("namespace sample", "namespace sample.shop"))
        controls(app, env, label)
        check_and_lint(app, "DSL " + label, env)
        for mode in ("debug", "release"):
            required_suite(app, "DSL " + label, mode, f"sample.dsl {name} ", minimum, env)
        if name == "defaults":
            tamper(app, env, target / "dsl/schema.blood")
        shutil.rmtree(target)
    require((app / "package.lock").read_bytes() == lock, "DSL application lock drift")
    check_deps("dsl", offline_lock(app, env), revision)
    instrument(work / "counts", direct / "profile")

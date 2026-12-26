"""Capture finalized documents, then generate and run each in an isolated runtime client."""

import hashlib
import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, check_and_lint, offline_lock, require, required_suite, run
from cli import Runner, build_cli, configure, target
from codegen import literal
from consumers import compile_control
from operations import sources
from reference import PROFILE, expected
from workspace import copy_workspace, dsl_workspace, runtime_workspace

CASES = ROOT / "tests/replay"
COMBINED = ROOT / "tests/fixtures/combined"
SCALARS = {"DateTime": dict(input="Instant", output="DisplayTime", encode="write_date", decode="read_date")}
# One independent operations target and namespace per capture.
REPLAY = {"profile": "Profile", "cards": "ProfileWithFragment", "nested": "Nested",
          "conditional": "Conditional", "update": "UpdateUser", "order": "Order", "write": "Write"}


def schema():
    return "\n".join(f.read_text() for f in [*sorted((COMBINED / "schema").glob("*.graphqls")),
                                             CASES / "schema.graphqls"])


def guide():
    section = (ROOT / "docs/client-design.md").read_text().split("### Promote a DSL selection to a file operation")[1]
    section = section.split("\n## 5.")[0]
    helper, commands = re.findall(r"^```(?:blood|sh)\n(.*?)^```$", section, re.M | re.S)
    calls = [line.split() for line in commands.strip().splitlines()]
    require([c[:2] for c in calls] == [["blood-gql", "generate"], ["blood-gql", "check"]], "Stale replay commands")
    return helper, calls


def generate(cli, root, label, mode, document):
    root.mkdir(parents=True)
    (root / "schema.graphqls").write_text(schema())
    (root / "input.graphql").write_text(document)
    configure(root, target(label, mode=mode, namespace="sample." + label, scalars=SCALARS, documents=["input.graphql"]))
    _, (write, check) = guide()
    cli.call(root, *write[1:], expect=("full generated",))
    cli.call(root, *check[1:], readonly=root, expect=("full current",))
    out = root / "generated" / label
    if mode == "operations":
        paths = sources(out)
        require(not any(p.startswith(("dsl/", "fragments/")) for p in paths)
                and sum(p.startswith("operations/") for p in paths) == 1, "Not a single runtime operation")
    return out


def import_client(app, label, out):
    shutil.copytree(out, app / label / "generated")
    if label in ("shop", "write", "update"):
        codec = (ROOT / "tests/generated/app.blood").read_text()
        (app / label / "dates.blood").write_text(codec.replace("namespace sample", "namespace sample." + label))


def stage_capture(cli, root):
    documents = [*sorted((COMBINED / "operations").rglob("*.graphql")), CASES / "inputs.graphql"]
    out = generate(cli, root / "original", "shop", "both", "\n".join(f.read_text() for f in documents))
    work = root / "capture"
    app = dsl_workspace(work)
    import_client(app, "shop", out)
    (app / "package.blood").write_text(
        'Package { name: "sample", caps: [], test_caps: [.Fs], deps: [Dep { name: "graphql_client", caps: [] }, '
        'Dep { name: "graphql_client_dsl", caps: [] }] }\n')
    (work / "exchange").mkdir()
    run(work, "blood", "pkg", "lock", "--offline")
    return work


def checked_source(app, name):
    request, _, response = expected(PROFILE / "expected")
    values = {"EXPECTED_REQUEST": request, "EXPECTED_REPLY": response,
              "NODE_REPLY": {"data": {"nodes": [{"_gql_type": "User", "id": "1", "name": "Ada"},
                                                {"_gql_type": "Team", "id": "2"}]}}}
    text = (CASES / (name + ".blood")).read_text()
    for key, value in values.items():
        text = text.replace(key, literal(json.dumps(value, separators=(",", ":"))))
    if name == "capture":
        text += "\n" + guide()[0]
    (app / (name + ".blood")).write_text(text)
    shutil.copyfile(CASES / "checks.blood", app / "checks.blood")


def observations(exchange):
    docs, requests = {}, {}
    labels = dict(REPLAY, private="Profile", alias="Profile", late="Order")
    require({p.name for p in exchange.iterdir()} == {f"{key}.{suffix}" for key in labels
                                                     for suffix in ("json", "graphql")}, "Incomplete captures")
    for label, name in labels.items():
        doc = (exchange / (label + ".graphql")).read_bytes()
        wire = json.loads((exchange / (label + ".json")).read_bytes())
        kind = "mutation" if name in {"UpdateUser", "Order", "Write"} else "query"
        require(wire["operationName"] == name and wire["query"].encode() == doc
                and doc.startswith(f"{kind} {name}(".encode()), f"{label}: wrong document")
        require(not any(value in doc for value in (b"private", b"572", "λ".encode(), b"Bearer", b"42")),
                f"{label}: leaked private option or bound value")
        docs[label], requests[label] = doc.decode(), wire
    request, sha, _ = expected(PROFILE / "expected")
    digests = {k: hashlib.sha256(v.encode()).hexdigest() for k, v in docs.items()}
    require(requests["profile"] == request and type(requests["profile"]["variables"]["first"]) is int
            and digests["profile"] == digests["private"] == sha and len(docs["profile"].encode()) == 111,
            "Reference Profile request differs")
    require(requests["private"]["variables"] == {"id": 'a"b\\λ', "first": 572}
            and requests["private"]["extensions"] == {"trace": "meta-private"} and digests["alias"] != sha
            and docs["alias"] == docs["profile"].replace("label:", "display:"), "Digest controls failed")
    require(docs["cards"].count("...UserFields") == 2 and docs["cards"].count("fragment UserFields") == 1
            and digests["cards"] != sha and requests["cards"]["variables"] == request["variables"],
            "Wrong named fragment request")
    require(re.findall(r"fragment (\w+) on", docs["nested"]) == ["Rows", "Summary", "Details"]
            and docs["nested"].count("__typename") == 1 and docs["nested"].count("@trace") == 2
            and requests["nested"]["variables"] == {"show": True, "trace": "private-trace"}, "Wrong nested closure")
    require(docs["order"] == docs["late"] ==
            "mutation Order($early: Boolean!) { a: save @include(if: $early) b: erase a: save }"
            and requests["order"]["variables"]["early"] is True and requests["late"]["variables"]["early"] is False,
            "Conditional write changed order")
    require(requests["update"]["variables"] == {"patch": {"id": "42", "nickname": None},
                                               "note": "", "notify": False}, "Wrong UpdateUser variables")
    require(requests["write"]["variables"] == {"by": {"slug": "ada"}, "date": "d:8",
            "patch": {"id": "42", "nickname": None, "notify": False, "tags": ["a", "b"], "count": 0,
                      "state": "ON", "at": "d:7"}}, "Mapped scalar bindings changed")
    return docs, requests


def stage_replay(cli, root, docs, requests):
    work = root / "runtime"
    app = runtime_workspace(work)
    app.mkdir()
    (app / "package.blood").write_text(
        'Package { name: "sample", caps: [], deps: [Dep { name: "graphql_client", caps: [] }] }\n')
    for label, key in [*((k, k) for k in REPLAY), ("renamed", "alias")]:
        out = generate(cli, root / "imports" / label, label, "operations", docs[key])
        import_client(app, label, out)
    require(not list(work.rglob("*.graphql*")) and not (work / "pkg/dsl").exists(), "Replay needs external inputs")
    branches = [f'        "{k}" => {literal(json.dumps(v, separators=(",", ":"), ensure_ascii=False))},'
                for k, v in requests.items()]
    (app / "wire.blood").write_text("namespace sample\nfn observed(label: str) -> str {\n    match label {\n"
                                    + "\n".join(branches) + '\n        _ => ""\n    }\n}\n')
    run(work, "blood", "pkg", "lock", "--offline")
    require(not offline_lock(work), "Unexpected replay dependency")
    return work


def enum_control(app, ns):
    caller = ('namespace sample\nfn probe(value: ' + ns + '.StateInput) -> ' + ns + '.Patch {\n'
              '    .{ id: "42", state: .Value(value.clone()) }\n}\n')
    compile_control(app, None, caller, caller.replace(".StateInput", ".State"),
                    f"type_mismatch: expected `sample.{ns}.StateInput`, found `sample.{ns}.State`")


def verify_replay(work, executables=None):
    if executables is None:
        executables = work / "tools"
        copy_workspace(executables)
        shutil.copytree(ROOT / ".blood/pkgs", executables / ".blood/pkgs")
        run(executables, "blood", "check")
        for mode in ("debug", "release"):
            build_cli(executables, executables / f"blood-gql-{mode}", mode)
    previous = None
    for mode in ("debug", "release"):
        cli = Runner(executables / f"blood-gql-{mode}")
        root = work / mode
        stage = stage_capture(cli, root)
        checked_source(stage / "sample", "capture")
        enum_control(stage / "sample", "shop")
        check_and_lint(stage, "Combined capture")
        required_suite(stage, "Combined capture", mode, "sample.capture ", 6)
        docs, requests = observations(stage / "exchange")
        replay = stage_replay(cli, root, docs, requests)
        checked_source(replay / "sample", "runtime")
        enum_control(replay / "sample", "write")
        check_and_lint(replay, "Runtime replay")
        required_suite(replay, "Runtime replay", mode, "sample.replay ", 5)
        current = docs, requests, sources(root / "imports")
        require(previous is None or previous == current, "Release changed captures or imported operations")
        previous = current


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify_replay(Path(temp))

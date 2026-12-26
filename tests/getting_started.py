"""Run the README examples as independent applications from a disposable checkout."""

import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import indent

from checks import ROOT, blood_json, offline_lock, rejected, require, required_suite, run
from cli import CONFIG, Runner
from example_generation import generate_examples, require_example
from operations import sources
from workspace import copy_workspace

TARGETS = {"operations": (CONFIG, ("shop", "edits"), 5),
           "dsl": ("selectors.json", ("catalog", "changes"), 3),
           "both": ("combined.json", ("store",), 4)}


def commands(doc):
    parts = doc.split("## Run the examples\n")
    require(len(parts) == 2, "README: missing quick start")
    setup = re.findall(r"^```sh\n(.*?)^```$", parts[1].split("\n## ")[0], re.S | re.M)
    require(len(setup) == 2 and setup[0].startswith("blood pkg fetch\n"), "README: missing acquisition")
    require("for mode in operations dsl both" in setup[1], "README: missing authoring mode")
    require('"$demo/blood-gql" check --config "$project/sample/graphql-client.json"' in setup[1],
            "README: missing check command")
    require(all(setup[1].count(f"blood --frozen test --{flag} -k 'sample.'") == 1
                for flag in ("dev", "release")), "README: missing execution command")
    return setup


def snippets():
    blocks = re.findall(r"^```blood\n(.*?)^```$", (ROOT / "README.md").read_text(), re.M | re.S)
    require(len(blocks) == 4, "README: expected two queries and two transport snippets")
    return blocks


def http_snippet():
    return '''namespace sample

test "HTTP example README stub" {
    let op = message()?
    let headers = http.ClientHeaders.new()
    headers.append("Content-Type","application/graphql-response+json")?
    let stub = http.ClientStubConfig { default_reply: .Some(.Ok {
        status: 200, headers: move headers, body: std.bytes.of_str("{\\"data\\":{\\"message\\":\\"Hello\\"}}")
    }) }
    let token = "dummy-token"
''' + indent(snippets()[3], "    ") + "}\n"


def readme_tests(mode):
    named, selected, adapter, _ = snippets()
    if mode == "operations":
        return 'namespace sample\ntest "readme custom provider" {\n' + indent(adapter, "    ") + "}\n"
    body = 'namespace sample\ntest "readme combined queries" {\n'
    for source, field in [(named, "data.user"), (selected, "card")]:
        body += "    provide { graphql_client.Recording([.Ok(profile_reply())]) } {\n"
        body += indent(source, "        ") + f'        assert {field} is .Some(u) && u.name == "Ada"\n    }}\n'
    return body + "}\n"


def check_app(dest, mode, cli, reference):
    app = dest / "sample"
    config, names, count = TARGETS[mode]
    require((app / CONFIG).read_bytes() == (ROOT / "examples" / config).read_bytes(), f"README {mode}: wrong config")
    if mode == "dsl":
        require(not list(app.rglob("*.graphql")), "README DSL project contains documents")
    cli.call(app, "check", readonly=app, expect=tuple(f"{n} full current" for n in names))
    cli.call(app, "generate", readonly=app, expect=tuple(f"{n} full current" for n in names))
    out = app / "generated"
    require({p.name for p in out.iterdir()} == set(names), f"README {mode}: unexpected targets")
    for name in names:
        require_example(out, name, mode)
        require(sources(out / name) == sources(reference / name), f"README: {name} example paths or bytes differ")
    info = blood_json(dest, "pkg", "info", "sample")
    require(not info["caps"] and not info["allow_ffi"], f"README {mode}: unexpected application grants")
    deps = offline_lock(dest)
    require([d["name"] for d in deps] == ([] if mode == "operations" else ["graphql"]),
            f"README {mode}: unexpected external packages")
    if mode != "dsl":
        if mode == "both":
            # The sample's reply helper is private to the file.
            with (app / "combined_tests.blood").open("a") as source:
                source.write("\n" + readme_tests(mode).removeprefix("namespace sample\n"))
        else:
            (app / "readme_tests.blood").write_text(readme_tests(mode))
        count += 1
    run(dest, "blood", "check")
    for build in ("debug", "release"):
        required_suite(dest, "README " + mode, build, "sample.", count)


def verify_guide(work):
    doc = (ROOT / "README.md").read_text()
    prep, start = commands(doc)
    for old, new, error in [("operations dsl both", "operations dsl", "missing authoring mode"),
                            ("check --config", "check --file", "missing check command"),
                            ("--dev -k", "--devlib -k", "missing execution command")]:
        with rejected(error):
            commands(doc.replace(old, new))
    checkout = work / "checkout"
    copy_workspace(checkout)
    shutil.copytree(ROOT / ".blood/pkgs", checkout / ".blood/pkgs")
    shutil.copytree(ROOT / "examples", checkout / "examples")
    for name in ("profile", "operations", "combined"):
        shutil.copytree(ROOT / "tests/fixtures" / name, checkout / "tests/fixtures" / name)
    # Acquisition is handled by the verifier. Build and execute the remaining
    # documented commands unchanged. Keep mktemp and all build locks disposable.
    script = prep.split("\n", 1)[1] + start + '\nprintf "\\nDEMO=%s\\n" "$demo"\n'
    result = subprocess.run(["sh", "-ec", script], cwd=checkout, text=True, capture_output=True,
                            env=dict(os.environ, TMPDIR=str(work), BLOOD_NO_VERDICT_CACHE="1"))
    require(result.returncode == 0, f"README commands failed\n{result.stdout}\n{result.stderr}")
    counts = re.findall(r"executed=(\d+) passed=(\d+) failed=0", result.stdout)
    expected = [(str(n), str(n)) for _, _, n in TARGETS.values() for _ in range(2)]
    require(counts == expected, f"README: expected {expected} runs, got {counts}")
    demo = Path(result.stdout.strip().split("\nDEMO=")[-1])
    require(demo.resolve().parent == work.resolve(), "README: expected a disposable project")
    cli = Runner(demo / "blood-gql")
    reference = generate_examples(work / "examples", "release", cli.exe)
    for mode in TARGETS:
        check_app(demo / mode, mode, cli, reference)
    print("README: all three projects, executable snippets and stale command controls passed")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify_guide(Path(temp))

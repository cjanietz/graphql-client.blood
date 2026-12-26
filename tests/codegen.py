"""Compile a grant-free caller of the public, in-memory generator."""

import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, blood_json, check_and_lint, require, required_suite
from generated import PAIRS, check_exports, verify_generated
from workspace import copy_workspace


def literal(text):
    return json.dumps(text, ensure_ascii=False).replace("$", "$$")


def configurations():
    docs = (ROOT / "pkg/codegen/README.md").read_text()
    examples = re.findall(r"^```json\n(.*?)^```$", docs, re.M | re.S)
    require(len(examples) >= 3, "Missing codegen examples")
    return examples


def fixture_sources(fixtures=("codegen", "profile")):
    """Embed the exact fixture bytes. The Blood generator runs without Fs."""
    functions = ["namespace graphql_client_codegen"]
    for fixture in fixtures:
        root = ROOT / "tests/fixtures" / fixture
        for role, pattern in [("sdl", "schema/*.graphqls"), ("docs", "operations/**/*.graphql")]:
            items = [f'.{{ name: "{p.relative_to(root)}", text: {literal(p.read_text())} }}'
                     for p in sorted(root.glob(pattern))]
            functions.append(f'fn {fixture}_{role}() -> Vec<Source> {{ [{", ".join(items)}] }}')
        if not (root / "schema/introspection.json").is_file():
            continue
        snapshot = (root / "schema/introspection.json").read_text()
        functions.append(f'fn {fixture}_json() -> Source {{ .{{ name: "schema.json", text: {literal(snapshot)} }} }}')
    return "\n\n".join(functions) + "\n"


def stage_codegen(dest):
    copy_workspace(dest)
    shutil.copytree(ROOT / ".blood/pkgs", dest / ".blood/pkgs")
    generator = dest / "pkg/codegen"
    shutil.copytree(ROOT / "tests/codegen_internal", generator, dirs_exist_ok=True)
    (generator / "fixtures.blood").write_text(fixture_sources())
    app = dest / "pkg/codegen_checks"
    shutil.copytree(ROOT / "tests/codegen", app)
    shutil.copytree(ROOT / "tests/codegen_export", dest / "pkg/codegen_export")
    shutil.copytree(ROOT / "tests/fixtures/codegen", dest / "fixture")
    for pair in PAIRS:
        for label in pair:
            (dest / "direct" / label).mkdir(parents=True)
    tests = ["namespace codegen_checks"]
    for i, example in enumerate(configurations()):
        count = len(json.loads(example)["targets"])
        tests.append(f'''test "config example {i}" {{
    let targets = graphql_client_codegen.read_config({literal(example)})?
    assert targets.len() == {count}
}}''')
    (app / "examples.blood").write_text("\n\n".join(tests) + "\n")
    info = blood_json(dest, "pkg", "info", "codegen_checks")
    require(info["deps"] == ["graphql_client_codegen"] and not info["caps"]
            and not info["allow_ffi"], "codegen: unexpected caller permissions")
    return app


def verify_codegen(dest):
    stage_codegen(dest)
    check_and_lint(dest, "Codegen caller")
    for mode in ("debug", "release"):
        required_suite(dest, "Generator", mode, "graphql_client_codegen.codegen ", 27)
        required_suite(dest, "Codegen caller", mode, "codegen_checks.", 6)
        required_suite(dest, "Generated sources", mode, "codegen_export.", 1)
        check_exports(dest / "direct")
    verify_generated(dest, dest / "direct")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify_codegen(Path(temp))

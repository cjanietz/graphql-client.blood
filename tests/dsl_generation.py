"""Stage schema-only inputs and check the complete owned selector model."""

import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import ROOT, blood_json, check_and_lint, require, required_suite
from codegen import literal
from dsl_apps import SUITES, verify_dsl_apps
from operations import sources
from workspace import copy_workspace


def schemas():
    out = ["namespace graphql_client_codegen"]
    for label in ("dsl", "profile", "operations", "codegen", "abstract"):
        root = ROOT / "tests/fixtures" / label / "schema"
        items = [f'.{{ name: "{p.name}", text: {literal(p.read_text())} }}'
                 for p in sorted(root.glob("*.graphqls"))]
        out.append(f'fn {label}_sdl() -> Vec<Source> {{ [{", ".join(items)}] }}')
        snapshot = root / "introspection.json"
        if snapshot.is_file():
            out.append(f'fn {label}_json() -> Source {{ .{{ name: "schema.json", text: {literal(snapshot.read_text())} }} }}')
    return "\n\n".join(out) + "\n"


def stage_dsl(dest):
    copy_workspace(dest)
    shutil.copytree(ROOT / ".blood/pkgs", dest / ".blood/pkgs")
    generator = dest / "pkg/codegen"
    shutil.copytree(ROOT / "tests/dsl_internal", generator, dirs_exist_ok=True)
    inputs = schemas()
    require("operationName" not in inputs and "query Profile" not in inputs,
            "DSL generation received executable or reference data")
    (generator / "fixtures.blood").write_text(inputs)
    shutil.copytree(ROOT / "tests/dsl_export", dest / "pkg/dsl_export")
    for label in SUITES:
        (dest / "direct" / label / "dsl").mkdir(parents=True)
    info = blood_json(dest, "pkg", "info", "graphql_client_codegen")
    require(info["deps"] == ["graphql"] and not info["caps"] and not info["allow_ffi"],
            "DSL generation must be grant-free")


def verify_dsl_generation(dest):
    stage_dsl(dest)
    check_and_lint(dest, "DSL generation")
    previous = None
    direct = dest / "direct"
    for mode in ("debug", "release"):
        required_suite(dest, "DSL generation", mode, "graphql_client_codegen.dsl ", 8)
        required_suite(dest, "DSL export", mode, "dsl_export.", 1)
        for label in ("profile", "models", "updates"):
            output = sources(direct / label)
            require(output and output == sources(direct / (label + "_json")),
                    f"DSL {mode}: {label} SDL and snapshot differ")
        generated = sources(direct)
        if previous is None:
            previous = generated
            for path in generated:
                (direct / path).unlink()
        else:
            require(generated == previous, "DSL: debug and release files differ")
    verify_dsl_apps(dest / "external", direct)


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        verify_dsl_generation(Path(temp))

"""Build the HTML example with the runtime alone and replay a real server reply."""

import argparse
import json
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import (ROOT, blood_json, cache_packages, check_and_lint, fetch_locked,
                    offline_lock, rejected, require, required_suite, run)
from cli import Runner, build_cli
from consumers import check_origin
from interop import stage_server
from workspace import MEMBERS, copy_workspace, runtime_workspace

EXAMPLE = ROOT / "examples/directory"
TESTS = ROOT / "tests/directory"
CACHE = ROOT / ".blood/directory/pkgs"
URL = "https://github.com/cjanietz/html.blood.git"
COMMIT = "efd3496f52cb9e13389539e2801ebef62eeca510"
HASH = "blake3:4679d5a327bec4ee473fd441d75fd714e2a452789adafc53782800fb78107c17"


def check_html(deps, info):
    require(len(deps) == 1 and deps[0]["name"] == "html_dsl", "Directory: expected only HTML")
    dep = deps[0]
    require((dep["rev"], dep["hash"], dep["version"], dep["path"]) == (COMMIT, HASH, "1.0.0", ""),
            "Directory: wrong HTML pin")
    check_origin(dep, info, URL, "Directory")
    require(info["deps"] == [] and info["caps"] == [] and not info["allow_ffi"], "Directory: HTML grants")


def stage_directory(dest, fetch=False):
    app = runtime_workspace(dest)
    app.mkdir()
    for name in ("package.blood", "directory.blood", "directory_tests.blood"):
        shutil.copyfile(EXAMPLE / name, app / name)
    shutil.copyfile(EXAMPLE / "package.lock", dest / "package.lock")
    if fetch:
        fetch_locked(dest, "HTML directory")
    else:
        require(CACHE.is_dir(), "Run python3 -B tests/directory.py --fetch first")
        shutil.copytree(CACHE, dest / ".blood/pkgs")
    deps = offline_lock(dest)
    info = blood_json(dest, "pkg", "info", "html_dsl")
    check_html(deps, info)
    with rejected("wrong HTML pin"):
        check_html([dict(deps[0], rev="0" * 40)], info)
    client = blood_json(dest, "pkg", "info", "sample")
    require(sorted(client["deps"]) == ["graphql_client", "html_dsl"] and
            not client["caps"] and not client["allow_ffi"], "Directory: unexpected application dependencies or grants")
    for folder, _ in MEMBERS.values():
        manifest = (ROOT / folder / "package.blood").read_text()
        require("html_dsl" not in manifest and "graphql_server" not in manifest,
                f"Directory: example dependency in {folder}")
    if fetch:
        cache_packages(dest, CACHE)
        print("Directory: pinned HTML 1.0.0 and offline lock verified")
    return app


def exchange(work, dest, mode):
    server = work / f"server-{mode}"
    stage_server(server)
    shutil.copyfile(TESTS / "server_tests.blood", server / "directory_tests.blood")
    shutil.copyfile(EXAMPLE / "schema.graphqls", server / "schema.graphqls")
    request = dest / "directory-request.json"
    required_suite(dest, "Directory request", mode, "sample.directory exchange capture ", 1)
    expected = {"operationName": "Directory", "query": "query Directory { ada jo }", "variables": {}}
    require(json.loads(request.read_bytes()) == expected, f"Directory {mode}: wrong observed request")
    shutil.copyfile(request, server / "request.json")
    check_and_lint(server, "Directory server")
    required_suite(server, "Directory server", mode, "profile_server.directory ", 1)
    require(json.loads((server / "response.json").read_bytes()) == {"data": {"ada": "<A&B>", "jo": "Jo"}},
            f"Directory {mode}: wrong server data")
    error = json.loads((server / "error.json").read_bytes())
    require(error["errors"][0]["message"] == "private resolver error", "Directory: missing private error")
    for name in ("response.json", "error.json"):
        shutil.copyfile(server / name, dest / f"directory-{name}")
    required_suite(dest, "Directory response", mode, "sample.directory exchange display ", 1)
    require((dest / "directory.html").read_text() == "<ul><li>&lt;A&amp;B&gt;</li><li>Jo</li></ul>",
            f"Directory {mode}: server reply did not render safely")
    require((server / "package.lock").read_bytes() == (ROOT / "tests/server/package.lock").read_bytes(),
            "Directory: changed server lock")


def verify_directory(work, cli_dir=None):
    if cli_dir is None:
        cli_dir = work / "tool"
        copy_workspace(cli_dir)
        shutil.copytree(ROOT / ".blood/pkgs", cli_dir / ".blood/pkgs")
        run(cli_dir, "blood", "check")
        for mode in ("debug", "release"):
            build_cli(cli_dir, cli_dir / f"blood-gql-{mode}", mode)
    for mode in ("debug", "release"):
        dest = work / mode
        app = stage_directory(dest)
        inputs = work / f"inputs-{mode}"
        inputs.mkdir()
        for name in ("graphql-client.json", "directory.graphql", "schema.graphqls"):
            shutil.copyfile(EXAMPLE / name, inputs / name)
        cli = Runner(cli_dir / f"blood-gql-{mode}")
        cli.call(inputs, "generate", expect=("people full generated",))
        cli.call(inputs, "check", readonly=inputs, expect=("people full current",))
        shutil.copytree(inputs / "generated", app / "generated", ignore=shutil.ignore_patterns("*.json"))
        check_and_lint(dest, "Directory application")
        required_suite(dest, "Directory views", mode, "sample.directory example ", 3)
        # Only the disposable exchange tests receive filesystem authority.
        manifest = app / "package.blood"
        manifest.write_text(manifest.read_text().replace('name: "sample"', 'name: "sample"\n    test_caps: [.Fs]'))
        shutil.copyfile(TESTS / "exchange_tests.blood", app / "exchange_tests.blood")
        run(dest, "blood", "check")
        exchange(work, dest, mode)
        check_html(offline_lock(dest), blood_json(dest, "pkg", "info", "html_dsl"))
        require((dest / "package.lock").read_bytes() == (EXAMPLE / "package.lock").read_bytes(),
                f"Directory {mode}: changed HTML lock")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="populate HTML and isolated server caches")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        root = Path(temp)
        if args.fetch:
            stage_directory(root / "html", fetch=True)
            stage_server(root / "server", fetch=True)
        else:
            verify_directory(root)

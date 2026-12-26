"""Install the current client sources like a downstream application would."""

import argparse
import json
import os
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import (GRAPHQL, GRAPHQL_HASH, HTTP_HASHES, ROOT, blood_json,
                    check_http_dep, offline_lock, rejected, require, required_suite,
                    run, test_members, test_suite)
from workspace import MEMBERS, WORKSPACE_FILES, copy_workspace

RUNTIME = "graphql_client"
DSL = "graphql_client_dsl"
HTTP = "graphql_client_http"
CONSUMERS = {"runtime": [RUNTIME], "dsl": [DSL], "combined": [RUNTIME, DSL]}
HTTP_CAPS = ["Clock", "Fs", "Net", "Process", "Random", "Scheduler"]
HTTP_GRAPH = {
    "sample": ([RUNTIME, HTTP, "http"], []),
    RUNTIME: ([], []),
    HTTP: ([RUNTIME, "http"], HTTP_CAPS),
    "http": (["schedule", "tls", "tls.io"], HTTP_CAPS),
    "schedule": ([], ["Clock"]),
    "tls": ([], ["Fs"]),
    "tls.io": (["tls"], ["Fs", "Net"]),
}


def snapshot(dest):
    """Build a throwaway Git revision even before the project has a HEAD."""
    copy_workspace(dest)

    def git(*args):
        return run(dest, "git", "-c", "core.hooksPath=/dev/null", *args).strip()

    git("init", "--quiet")
    git("add", "--force", "--", *WORKSPACE_FILES)
    git("-c", "user.name=Client package test", "-c", "user.email=client@example.invalid",
        "commit", "--quiet", "--no-gpg-sign", "-m", "Local client package fixture")
    revision = git("rev-parse", "HEAD")
    paths = git("ls-tree", "-r", "--name-only", revision).splitlines()
    require(paths == sorted(WORKSPACE_FILES), "Git snapshot contents differ from the allowlist")
    for path in paths:
        require(git("rev-parse", f"HEAD:{path}") == git("hash-object", "--no-filters", str(ROOT / path)),
                f"Git snapshot differs from the working source: {path}")
    return dest.resolve().as_uri(), revision


def check_deps(label, deps, revision):
    expected = {RUNTIME: ("pkg/runtime", revision)}
    if DSL in CONSUMERS[label]:
        expected.update({DSL: ("pkg/dsl", revision), "graphql": ("", GRAPHQL)})
    seen = set()
    for package in deps:
        name = package["name"]
        require(name in expected, f"{label}: unexpected package {name}")
        require(name not in seen, f"{label}: duplicate package {name}")
        seen.add(name)
        require((package["path"], package["rev"]) == expected[name],
                f"{label}: wrong path or revision for {name}")
        if name == "graphql":
            require(package["hash"] == GRAPHQL_HASH, f"{label}: wrong GraphQL content")
    require(seen == set(expected), f"{label}: missing {sorted(set(expected) - seen)}")


def install(dest, label, url, revision, env):
    dest.mkdir()
    (dest / "package.blood").write_text('Package { name: "sample", caps: [] }\n')
    (dest / "lib.blood").write_text("namespace sample\n")
    for name in CONSUMERS[label]:
        run(dest, "blood", "pkg", "add", url, f"--rev={revision}", f"--name={name}",
            f"--path={MEMBERS[name][0]}", env=env)
    deps = blood_json(dest, "pkg", "lock", env=env)["deps"]
    check_deps(label, deps, revision)
    app = blood_json(dest, "pkg", "info", "sample", env=env)
    require(sorted(app["deps"]) == CONSUMERS[label], f"{label}: wrong direct dependencies")
    require(not app["caps"] and not app["allow_ffi"], f"{label}: unexpected application grants")
    for package in deps:
        info = blood_json(dest, "pkg", "info", package["name"], env=env)
        require(not info["caps"] and not info["allow_ffi"],
                f"{label}: unexpected authority for {package['name']}")
        if package["name"] in MEMBERS:
            require(info["source"]["url"] == url, f"{label}: unexpected source for {package['name']}")
    print(f"{label}: {len(deps)} locked dependencies, no host grants", flush=True)
    return deps


@contextmanager
def operation_consumer(work, files, caller):
    """Compile nested in-memory output and an inline caller in a runtime-only Git install."""
    app = work / "app"
    env = dict(os.environ, BLOOD_PKG_ALLOW_LOCAL="1")
    url, revision = snapshot(work / "packages")
    install(app, "runtime", url, revision, env)
    original = (app / "package.lock").read_bytes()
    for path, source in files.items():
        target = app / "generated/shop" / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source)
    (app / "lib.blood").write_text(caller)
    yield app, env
    require((app / "package.lock").read_bytes() == original, "Operation consumer changed its lock")
    check_deps("runtime", offline_lock(app, env), revision)


def compile_control(app, env, good, bad, diagnostic):
    probe = app / "probe.blood"
    probe.write_text(good)
    run(app, "blood", "check", env=env)
    probe.write_text(bad)
    with rejected(diagnostic):
        run(app, "blood", "check", env=env)
    probe.unlink()


def test_installation(dest, label, env, offline=False):
    suite = f"{label} offline" if offline else label
    test_members(dest, suite, {RUNTIME, *CONSUMERS[label]}, env)
    if label == "runtime":
        count = 7
        prefixes = ("sample.named example", "sample.mutation example", "sample.fields.codec example")
    else:
        count = 4
        prefixes = ("sample.projection example Profile", "sample.projection example invalid",
                    "sample.selector mutation example", "sample.values.selector codec example")
    for mode in ("debug", "release"):
        tests = test_suite(dest, f"{suite} Git examples", mode, "sample.", env=env)
        for prefix in prefixes:
            require(len(tests) >= count and any(t.startswith(prefix) for t in tests),
                    f"{suite} {mode}: missing example {prefix}")


def verify_consumer(dest, label, url, revision, env, generated=None):
    deps = install(dest, label, url, revision, env)
    with rejected(f"{label}: unexpected package extra"):
        check_deps(label, [*deps, dict(deps[0], name="extra")], revision)
    with rejected(f"{label}: duplicate package {deps[0]['name']}"):
        check_deps(label, [*deps, deps[0]], revision)
    with rejected(f"{label}: wrong path or revision for {RUNTIME}"):
        changed = [dict(d, rev="0" * 40) if d["name"] == RUNTIME else d for d in deps]
        check_deps(label, changed, revision)

    from example_generation import install_examples
    if label == "runtime":
        install_examples(dest, "release", ("shop", "edits", "fields"), generated)
        examples, namespace, cases = ("encoder", "adapter", "named", "mutation"), "fields", "operations"
    else:
        install_examples(dest, "release", ("catalog", "changes", "values"), generated)
        examples, namespace, cases = ("projection", "selection-mutation"), "values", "dsl_generated"
    for example in examples:
        filename = example.replace("-", "_") + "_tests.blood"
        shutil.copyfile(ROOT / "examples" / f"{example}.blood.example", dest / filename)
    codecs = (ROOT / "tests/generated/app.blood").read_text()
    (dest / "codecs.blood").write_text(codecs.replace("namespace sample", f"namespace sample.{namespace}"))
    shutil.copyfile(ROOT / "tests" / cases / "codec_tests.blood", dest / "codec_tests.blood")
    for path in dest.rglob("*"):
        if ".blood" in path.relative_to(dest).parts:
            continue
        require(not path.is_file() or path.suffix in (".blood", ".lock"),
                f"Unexpected consumer input {path.name}")
    run(dest, "blood", "check", env=env)
    test_installation(dest, label, env)
    check_deps(label, offline_lock(dest, env), revision)
    test_installation(dest, label, env, offline=True)


def check_http_grants(manifest):
    # pkg info reports the effective caps, so it cannot detect unused extra
    # authority on a Grant. Compare the three declarations in the example too.
    compact = "".join(manifest.split())
    approved = []
    for package in HTTP_GRAPH["http"][0]:
        caps = ",".join("." + cap for cap in HTTP_GRAPH[package][1])
        approved.append(f'Grant{{via:["http","{package}"],caps:[{caps}]}}')
    grants = re.findall(r"Grant\{[^{}]*\}", compact)
    require(len(grants) == compact.count("Grant{") and sorted(grants) == sorted(approved),
            "HTTP Git: unexpected transitive grants")


def check_http_graph(deps, info, url, revision):
    seen = set()
    for package in deps:
        name = package["name"]
        require(name in HTTP_GRAPH and name != "sample", f"HTTP Git: unexpected package {name}")
        require(name not in seen, f"HTTP Git: duplicate package {name}")
        seen.add(name)
        require(not package["allow_ffi"] and not package["c_sources"] and not package["libs"],
                f"HTTP Git: native access for {name}")
        if name in HTTP_HASHES:
            check_http_dep(package, "HTTP Git")
            origin = "https://github.com/anomalyco/blood.git"
        else:
            require(package["path"] == MEMBERS[name][0] and package["rev"] == revision,
                    f"HTTP Git: wrong path or revision for {name}")
            origin = url
        source = info[name]["source"]
        require(source["kind"] == "git" and source["url"] == origin and
                source["commit"] == package["rev"] and source["path"] == package["path"] and
                source["hash"] == package["hash"] and re.fullmatch("blake3:[0-9a-f]{64}", package["hash"]),
                f"HTTP Git: wrong source or hash for {name}")
    require(seen == set(HTTP_GRAPH) - {"sample"}, "HTTP Git: incomplete package graph")
    for name, (edges, caps) in HTTP_GRAPH.items():
        require(sorted(info[name]["deps"]) == edges and not info[name]["allow_ffi"] and
                sorted(info[name]["caps"]) == caps, f"HTTP Git: wrong dependencies or grants for {name}")


def verify_http_consumer(dest, url, revision, env):
    """Resolve the same manifest and run the same example shipped to users."""
    dest.mkdir()
    template = (ROOT / "examples/http-package.blood.example").read_text()
    check_http_grants(template)
    with rejected("HTTP Git: unexpected transitive grants"):
        check_http_grants(template.replace("[.Clock]", "[.Clock, .Env]"))
    manifest = template.replace('"CLIENT_URL"', json.dumps(url)).replace("CLIENT_REV", revision)
    (dest / "package.blood").write_text(manifest)
    shutil.copyfile(ROOT / "examples/http.blood.example", dest / "http_tests.blood")
    # A fresh lock otherwise refreshes Blood's release tag over HTTPS. The
    # workspace fetch and earlier Git installs have primed both mirrors.
    local = url.startswith("file:")
    flags = ("--offline",) if local else ()
    deps = blood_json(dest, "pkg", "lock", *flags, env=env)["deps"]
    info = {name: blood_json(dest, "pkg", "info", name, env=env) for name in HTTP_GRAPH}
    check_http_graph(deps, info, url, revision)
    if local:
        for name in (RUNTIME, HTTP):
            cache = dest / info[name]["cache_path"]
            directory = MEMBERS[name][0]
            expected = {Path(p).name: (ROOT / p).read_bytes() for p in WORKSPACE_FILES
                        if p.startswith(directory + "/")}
            require({p.name: p.read_bytes() for p in cache.iterdir()} == expected,
                    f"HTTP Git: installed {name} differs from snapshot")
    with rejected("HTTP Git: unexpected package extra"):
        check_http_graph([*deps, dict(deps[0], name="extra")], info, url, revision)
    with rejected("HTTP Git: duplicate package"):
        check_http_graph([*deps, deps[0]], info, url, revision)
    for name, field, value, message in (
            (RUNTIME, "rev", "0" * 40, "wrong path or revision"),
            (HTTP, "path", "pkg/dsl", "wrong path or revision"),
            (HTTP, "hash", "blake3:" + "0" * 64, "wrong source or hash"),
            ("tls", "hash", "blake3:" + "0" * 64, "wrong HTTP dependency")):
        changed = [{**d, field: value} if d["name"] == name else d for d in deps]
        with rejected(f"HTTP Git: {message}"):
            check_http_graph(changed, info, url, revision)
    for name in ("sample", RUNTIME, HTTP, "tls.io"):
        changed = dict(info[name], caps=[*info[name]["caps"], "Env"])
        with rejected(f"HTTP Git: wrong dependencies or grants for {name}"):
            check_http_graph(deps, {**info, name: changed}, url, revision)
    print("HTTP Git: six dependencies, pinned sources and scoped grants", flush=True)
    original = (dest / "package.lock").read_bytes()
    run(dest, "blood", "check", env=env)
    for label in ("HTTP Git", "HTTP Git offline"):
        if label.endswith("offline"):
            check_http_graph(offline_lock(dest, env), info, url, revision)
        test_members(dest, label, {RUNTIME, HTTP}, env)
        for mode in ("debug", "release"):
            required_suite(dest, label + " example", mode, "sample.HTTP example ", 2, env)
        require((dest / "package.lock").read_bytes() == original, f"{label}: lockfile changed")


def verify_consumers(work, source=None, generated=None):
    if generated is None:
        from example_generation import generate_examples
        generated = generate_examples(work / "examples", "release")
    env = os.environ.copy()
    if source is None:
        source = snapshot(work / "packages")
        env["BLOOD_PKG_ALLOW_LOCAL"] = "1"
    else:
        env.pop("BLOOD_PKG_ALLOW_LOCAL", None)
    url, revision = source
    for label in CONSUMERS:
        verify_consumer(work / label, label, url, revision, env, generated)
    verify_http_consumer(work / "http", url, revision, env)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", nargs=2, metavar=("HTTPS_URL", "COMMIT"))
    args = parser.parse_args()
    if args.published:
        url, revision = args.published
        if not url.startswith("https://") or not re.fullmatch("[0-9a-f]{40}", revision):
            parser.error("--published requires an HTTPS URL and full Git commit")
    with TemporaryDirectory() as temp:
        verify_consumers(Path(temp), args.published)

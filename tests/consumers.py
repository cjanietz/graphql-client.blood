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
from distribution import (check_candidate, clean_checkout, installation, published_environment,
                          published_tag, require_published, verify_controls)
from workspace import MEMBERS, WORKSPACE_FILES, copy_workspace

RUNTIME = "graphql_client"
DSL = "graphql_client_dsl"
HTTP = "graphql_client_http"
CONSUMERS = {"runtime": [RUNTIME], "dsl": [DSL], "combined": [RUNTIME, DSL]}
GRAPHQL_URL = "https://github.com/cjanietz/graphql.blood.git"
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


def check_origin(package, info, origin, label):
    name = package["name"]
    source = info["source"]
    require(source["kind"] == "git" and source["url"] == origin and
            source["commit"] == package["rev"] and source.get("path", "") == package["path"] and
            source["hash"] == package["hash"] and re.fullmatch("blake3:[0-9a-f]{64}", package["hash"]),
            f"{label}: wrong source or hash for {name}")
    require(not package["allow_ffi"] and not package["c_sources"] and not package["libs"],
            f"{label}: native access for {name}")


def check_client_sources(dest, name, info):
    directory = MEMBERS[name][0]
    cache = dest / info["cache_path"]
    expected = {Path(p).name: (ROOT / p).read_bytes() for p in WORKSPACE_FILES if p.startswith(directory + "/")}
    actual = {p.name: p.read_bytes() for p in cache.glob("*.blood") if p.is_file() and not p.is_symlink()}
    require(actual == expected, f"{dest.name}: installed {name} differs from candidate sources")


def check_package(label, package, info, url):
    name = package["name"]
    check_origin(package, info, GRAPHQL_URL if name == "graphql" else url, label)
    edges = ["graphql", RUNTIME] if name == DSL else []
    require(sorted(info["deps"]) == edges and not info["caps"] and not info["allow_ffi"],
            f"{label}: wrong dependencies or grants for {name}")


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
        check_package(label, package, info, url)
        if package["name"] in MEMBERS:
            check_client_sources(dest, package["name"], info)
        with rejected(f"{label}: wrong dependencies or grants"):
            check_package(label, package, dict(info, caps=["Env"]), url)
        with rejected(f"{label}: wrong source or hash"):
            check_package(label, package, dict(info, source=dict(info["source"], url="wrong")), url)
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
        count = 8
        prefixes = ("sample.named example", "sample.mutation example", "sample.fields.codec example",
                    "sample.runtime example use a custom adapter")
    else:
        count = 4
        prefixes = ("sample.projection example Profile", "sample.projection example invalid",
                    "sample.selector mutation example", "sample.values.selector codec example")
    if label == "combined":
        count += 4
        prefixes += ("sample.combined example named", "sample.combined example two",
                     "sample.combined example mutation", "sample.combined example mapped")
    counts = {}
    for mode in ("debug", "release"):
        tests = test_suite(dest, f"{suite} Git examples", mode, "sample.", env=env)
        for prefix in prefixes:
            require(len(tests) >= count and any(t.startswith(prefix) for t in tests),
                    f"{suite} {mode}: missing example {prefix}")
        counts[mode] = len(tests)
    return counts


def verify_consumer(dest, label, url, revision, env, generated=None):
    deps = install(dest, label, url, revision, env)
    original = (dest / "package.lock").read_bytes()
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
    if label == "combined":
        install_examples(dest, "release", ("store",), generated)
        examples += ("combined",)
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
    if label == "combined":
        good = ('namespace sample\ntest "probe" { let api = store.Api.new()?\n'
                '    let _ = api.query("Ok") { q => q.user(.{ id: "42" }) { u => '
                'u.spread_user_fields(.{ first: 3 }) } }?\n}\n')
        compile_control(dest, env, good, good.replace('first: 3', 'first: "wrong"'),
                        "type_mismatch: expected `i32`, found `str`")
        compile_control(dest, env, good, good.replace('u.spread_user_fields(.{ first: 3 })',
                        'u.posts(.{ first: 3 }) { p => p.spread_user_fields(.{ first: 3 }) }'),
                        "dot_call: spread_user_fields (sample.probe)")
    run(dest, "blood", "check", env=env)
    initial = test_installation(dest, label, env)
    check_deps(label, offline_lock(dest, env), revision)
    offline = test_installation(dest, label, env, offline=True)
    require((dest / "package.lock").read_bytes() == original, f"{label}: install changed lockfile")
    return installation(dest, deps, {"initial": initial, "offline": offline}, url)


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


def http_graph(combined):
    if not combined:
        return HTTP_GRAPH
    return {**HTTP_GRAPH, "sample": ([RUNTIME, DSL, HTTP, "http"], []),
            DSL: (["graphql", RUNTIME], []), "graphql": ([], [])}


def check_http_graph(deps, info, url, revision, graph):
    seen = set()
    for package in deps:
        name = package["name"]
        require(name in graph and name != "sample", f"HTTP Git: unexpected package {name}")
        require(name not in seen, f"HTTP Git: duplicate package {name}")
        seen.add(name)
        if name == "graphql":
            require(package["path"] == "" and package["rev"] == GRAPHQL and package["hash"] == GRAPHQL_HASH,
                    "HTTP Git: wrong GraphQL dependency")
            origin = GRAPHQL_URL
        elif name in HTTP_HASHES:
            check_http_dep(package, "HTTP Git")
            origin = "https://github.com/anomalyco/blood.git"
        else:
            require(package["path"] == MEMBERS[name][0] and package["rev"] == revision,
                    f"HTTP Git: wrong path or revision for {name}")
            origin = url
        check_origin(package, info[name], origin, "HTTP Git")
    require(seen == set(graph) - {"sample"}, "HTTP Git: incomplete package graph")
    for name, (edges, caps) in graph.items():
        require(sorted(info[name]["deps"]) == edges and not info[name]["allow_ffi"] and
                sorted(info[name]["caps"]) == caps, f"HTTP Git: wrong dependencies or grants for {name}")


def verify_http_consumer(dest, url, revision, env, generated, combined):
    """Resolve the same manifest and run the same example shipped to users."""
    dest.mkdir()
    template = (ROOT / "examples/http-package.blood.example").read_text()
    from example_generation import install_examples
    graph = http_graph(combined)
    if combined:
        template = template.replace("    deps: [", """    deps: [
        Dep {
            name: "graphql_client_dsl"
            source: .Git { url: "CLIENT_URL", rev: "CLIENT_REV", path: "pkg/dsl" }
            caps: []
        }""")
    check_http_grants(template)
    with rejected("HTTP Git: unexpected transitive grants"):
        check_http_grants(template.replace("[.Clock]", "[.Clock, .Env]"))
    manifest = template.replace('"CLIENT_URL"', json.dumps(url)).replace("CLIENT_REV", revision)
    (dest / "package.blood").write_text(manifest)
    from getting_started import http_snippet
    shutil.copyfile(ROOT / "examples/http.blood.example", dest / "http_tests.blood")
    (dest / "readme_tests.blood").write_text(http_snippet())
    suffix = "combined" if combined else "named"
    install_examples(dest, "release", ("store",) if combined else ("shop",), generated)
    shutil.copyfile(ROOT / "examples" / f"http-{suffix}.blood.example", dest / "generated_tests.blood")
    # A fresh lock otherwise refreshes Blood's release tag over HTTPS. The
    # workspace fetch and earlier Git installs have primed both mirrors.
    local = url.startswith("file:")
    flags = ("--offline",) if local else ()
    deps = blood_json(dest, "pkg", "lock", *flags, env=env)["deps"]
    info = {name: blood_json(dest, "pkg", "info", name, env=env) for name in graph}
    check_http_graph(deps, info, url, revision, graph)
    for name in graph.keys() & MEMBERS.keys():
        check_client_sources(dest, name, info[name])
    with rejected("HTTP Git: unexpected package extra"):
        check_http_graph([*deps, dict(deps[0], name="extra")], info, url, revision, graph)
    with rejected("HTTP Git: duplicate package"):
        check_http_graph([*deps, deps[0]], info, url, revision, graph)
    for name, field, value, message in (
            (RUNTIME, "rev", "0" * 40, "wrong path or revision"),
            (HTTP, "path", "pkg/dsl", "wrong path or revision"),
            (HTTP, "hash", "blake3:" + "0" * 64, "wrong source or hash"),
            ("tls", "hash", "blake3:" + "0" * 64, "wrong HTTP dependency")):
        changed = [{**d, field: value} if d["name"] == name else d for d in deps]
        with rejected(f"HTTP Git: {message}"):
            check_http_graph(changed, info, url, revision, graph)
    if combined:
        with rejected("HTTP Git: wrong GraphQL dependency"):
            check_http_graph([dict(d, rev="0" * 40) if d["name"] == "graphql" else d for d in deps],
                             info, url, revision, graph)
    for name in graph:
        changed = dict(info[name], caps=[*info[name]["caps"], "Env"])
        with rejected(f"HTTP Git: wrong dependencies or grants for {name}"):
            check_http_graph(deps, {**info, name: changed}, url, revision, graph)
    require(len(deps) == (8 if combined else 6), "Unexpected HTTP graph size")
    print(f"{suffix} HTTP Git: {len(deps)} dependencies, pinned sources and scoped grants", flush=True)
    original = (dest / "package.lock").read_bytes()
    run(dest, "blood", "check", env=env)
    counts = {}
    for phase in ("initial", "offline"):
        label = f"{suffix} HTTP Git" + (" offline" if phase == "offline" else "")
        if phase == "offline":
            check_http_graph(offline_lock(dest, env), info, url, revision, graph)
        test_members(dest, label, graph.keys() & MEMBERS.keys(), env)
        counts[phase] = {}
        for mode in ("debug", "release"):
            tests = required_suite(dest, label + " example", mode, "sample.HTTP example ", 4, env)
            counts[phase][mode] = len(tests)
        require((dest / "package.lock").read_bytes() == original, f"{label}: lockfile changed")
    return installation(dest, deps, counts, url)


def verify_consumers(work, source=None, generated=None):
    published = source is not None
    if published:
        url, revision = source
        check_candidate(url, revision)
        clean_checkout(revision)
        env = published_environment(work)
        before = published_tag(url, revision, env)
    else:
        env = dict(os.environ, BLOOD_PKG_ALLOW_LOCAL="1")
        url, revision = snapshot(work / "packages")
    if generated is None:
        from example_generation import generate_examples
        generated = generate_examples(work / "examples", "release")
    rows = {}
    for label in CONSUMERS:
        rows[label] = verify_consumer(work / label, label, url, revision, env, generated)
    for name, combined in (("http", False), ("combined-http", True)):
        rows[name] = verify_http_consumer(work / name, url, revision, env, generated, combined)
    evidence = dict(source="https" if published else "local", url=url, revision=revision,
                    local_allowed="BLOOD_PKG_ALLOW_LOCAL" in env, fresh_cache=published, installations=rows)
    if published:
        clean_checkout(revision)
        evidence["tag_commit"] = published_tag(url, revision, env)
        require(evidence["tag_commit"] == before, "Published tag changed during verification")
        require_published(evidence, url, revision)
        print(f"Verified five HTTPS installations at {revision}")
        print(json.dumps(evidence, sort_keys=True))
    else:
        verify_controls(evidence)
        print(f"Local package snapshot {revision} passed. HTTPS distribution remains unverified.")
    return evidence


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--published", nargs=2, metavar=("HTTPS_URL", "COMMIT"))
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        verify_consumers(Path(temp), args.published)

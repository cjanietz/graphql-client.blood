"""Install the current client sources like a downstream application would."""

import argparse
import os
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import (GRAPHQL, GRAPHQL_HASH, ROOT, blood_json, offline_lock,
                    rejected, require, run, test_members, test_suite)
from workspace import MEMBERS, WORKSPACE_FILES, copy_workspace

RUNTIME = "graphql_client"
DSL = "graphql_client_dsl"
CONSUMERS = {"runtime": [RUNTIME], "dsl": [DSL], "combined": [RUNTIME, DSL]}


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


def test_installation(dest, label, env, offline=False):
    suite = f"{label} offline" if offline else label
    test_members(dest, suite, {RUNTIME, *CONSUMERS[label]}, env)
    if label == "runtime":
        for mode in ("debug", "release"):
            tests = test_suite(dest, f"{suite} Git examples", mode, "sample.", env=env)
            require(len(tests) >= 5 and any(t.startswith("sample.named example") for t in tests),
                    f"{suite} {mode}: missing runtime-only examples")


def verify_consumer(dest, label, url, revision, env):
    deps = install(dest, label, url, revision, env)
    with rejected(f"{label}: unexpected package extra"):
        check_deps(label, [*deps, dict(deps[0], name="extra")], revision)
    with rejected(f"{label}: duplicate package {deps[0]['name']}"):
        check_deps(label, [*deps, deps[0]], revision)
    with rejected(f"{label}: wrong path or revision for {RUNTIME}"):
        changed = [dict(d, rev="0" * 40) if d["name"] == RUNTIME else d for d in deps]
        check_deps(label, changed, revision)

    if label == "runtime":
        for example in ("encoder", "adapter", "named"):
            shutil.copyfile(ROOT / "examples" / f"{example}.blood.example", dest / f"{example}_tests.blood")
    run(dest, "blood", "check", env=env)
    test_installation(dest, label, env)
    check_deps(label, offline_lock(dest, env), revision)
    test_installation(dest, label, env, offline=True)


def verify_consumers(work, source=None):
    env = os.environ.copy()
    if source is None:
        source = snapshot(work / "packages")
        env["BLOOD_PKG_ALLOW_LOCAL"] = "1"
    else:
        env.pop("BLOOD_PKG_ALLOW_LOCAL", None)
    url, revision = source
    for label in CONSUMERS:
        verify_consumer(work / label, label, url, revision, env)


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

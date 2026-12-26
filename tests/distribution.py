"""Tie published installation evidence to the exact candidate and its HTTPS source."""

import hashlib
import os
import re
from copy import deepcopy
from urllib.parse import urlsplit

from checks import ROOT, rejected, require, run
from workspace import MEMBERS

VERSION = "0.1.0"
TAG = f"refs/tags/v{VERSION}"
CLIENT = "graphql_client"
DSL = "graphql_client_dsl"
HTTP = "graphql_client_http"
# (locked dependencies, minimum example count, installed client packages)
INSTALLATIONS = {"runtime": (1, 8, (CLIENT,)), "dsl": (3, 4, (CLIENT, DSL)),
                 "combined": (3, 8, (CLIENT, DSL)), "http": (6, 4, (CLIENT, HTTP)),
                 "combined-http": (8, 4, (CLIENT, DSL, HTTP))}


def check_candidate(url, revision):
    parts = urlsplit(url)
    require(parts.scheme == "https" and parts.hostname and not parts.username and not parts.password
            and not parts.query and not parts.fragment and parts.path.strip("/") and not re.search(r"\s", url),
            "Expected a public HTTPS repository URL without credentials")
    require(re.fullmatch(r"[a-f0-9]{40}", revision) and revision != "0" * 40, "Expected a full Git commit")


def clean_checkout(revision):
    require(run(ROOT, "git", "rev-parse", "HEAD").strip() == revision, "Candidate differs from checkout HEAD")
    require(not run(ROOT, "git", "status", "--porcelain", "--untracked-files=all").strip(),
            "Use a clean candidate checkout")


def published_environment(work):
    home = work / "fresh-home"
    home.mkdir(parents=True)
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("GIT_", "BLOOD_PKG_"))}
    return dict(env, HOME=str(home), XDG_CACHE_HOME=str(home / ".cache"),
                GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                GIT_ALLOW_PROTOCOL="https", GIT_TERMINAL_PROMPT="0")


def resolve_tag(output):
    refs = {}
    for line in output.splitlines():
        oid, name = line.split()
        require(name in (TAG, TAG + "^{}") and name not in refs and re.fullmatch("[0-9a-f]{40}", oid),
                "Unexpected tag response")
        refs[name] = oid
    require(not refs or TAG in refs, "Incomplete tag response")
    return refs.get(TAG + "^{}", refs.get(TAG))


def published_tag(url, revision, env):
    raw = run(ROOT, "git", "ls-remote", "--tags", url, TAG, TAG + "^{}", env=env)
    tag = resolve_tag(raw)
    require(tag in (None, revision), f"Conflicting v{VERSION} tag")
    return tag


def installation(dest, deps, counts, url):
    packages = {p["name"]: {"url": url, "revision": p["rev"], "path": p["path"], "version": p["version"]}
                for p in deps if p["name"] in MEMBERS}
    return dict(dependencies=len(deps), packages=packages, examples=counts,
                lock_sha256=hashlib.sha256((dest / "package.lock").read_bytes()).hexdigest())


def check_installations(rows, url, revision):
    require(isinstance(rows, dict) and rows.keys() == INSTALLATIONS.keys(), "Missing or unexpected installation")
    for label, (size, minimum, libraries) in INSTALLATIONS.items():
        row = rows[label]
        expected = {name: dict(url=url, revision=revision, path=MEMBERS[name][0], version=VERSION)
                    for name in libraries}
        require(row.get("packages") == expected, f"{label}: wrong client source, revision, path or version")
        require(row.get("dependencies") == size and re.fullmatch(r"[a-f0-9]{64}", row.get("lock_sha256", "")),
                f"{label}: missing dependency or lock evidence")
        runs = row.get("examples", {})
        require(set(runs) == {"initial", "offline"} and runs["initial"] == runs["offline"] and
                set(runs["initial"]) == {"debug", "release"} and
                all(type(n) is int and n >= minimum for n in runs["initial"].values()),
                f"{label}: incomplete example runs")


def require_published(report, url, revision):
    require(report and report.get("source") == "https", "Missing published HTTPS evidence")
    check_candidate(url, revision)
    require(report.get("url") == url and report.get("revision") == revision, "Wrong distribution candidate")
    require(report.get("local_allowed") is False and report.get("fresh_cache") is True,
            "Missing clean HTTPS installation environment")
    require("tag_commit" in report and report["tag_commit"] in (None, revision), f"Conflicting v{VERSION} tag")
    check_installations(report.get("installations"), url, revision)


def verify_controls(local):
    """Test the decision on a disposable copy. No synthetic evidence is returned or saved."""
    url, revision = "https://example.invalid/client.git", local["revision"]
    check_installations(local["installations"], local["url"], revision)
    for absent in (None, {}, local):
        with rejected("Missing published HTTPS evidence"):
            require_published(absent, url, revision)
    for bad in (local["url"], "http://example.invalid/client", "https://token@example.invalid/client"):
        with rejected("public HTTPS"):
            check_candidate(bad, revision)
    wrong = "1" * 40
    require(resolve_tag("") is None and resolve_tag(f"{revision} {TAG}") == revision
            and resolve_tag(f"{wrong} {TAG}\n{revision} {TAG}^{{}}") == revision, "Incorrect tag resolution")
    probe = dict(source="https", url=url, revision=revision, local_allowed=False, fresh_cache=True,
                 tag_commit=revision, installations=deepcopy(local["installations"]))
    for row in probe["installations"].values():
        for package in row["packages"].values():
            package["url"] = url
    require_published(probe, url, revision)
    for patch, reason in [(dict(revision=wrong), "Wrong distribution candidate"),
                          (dict(tag_commit=wrong), "Conflicting"), (dict(local_allowed=True), "environment"),
                          (dict(fresh_cache=False), "environment"), (dict(installations={}), "Missing or unexpected")]:
        with rejected(reason):
            require_published(dict(probe, **patch), url, revision)
    for name in INSTALLATIONS:
        bad = deepcopy(probe)
        bad["installations"][name]["packages"][CLIENT]["revision"] = wrong
        with rejected(f"{name}: wrong client source"):
            require_published(bad, url, revision)
        bad = deepcopy(probe)
        bad["installations"][name]["examples"]["offline"]["release"] = 0
        with rejected(f"{name}: incomplete example runs"):
            require_published(bad, url, revision)
    print("Distribution controls: local snapshot, absent HTTPS, wrong revision, failed install and tag conflict rejected")


def verify_release_notes(workspace, generated):
    """Check release compatibility against the staged packages and the actual CLI output."""
    import json
    from checks import GRAPHQL, blood_json
    from dsl_benchmark import compare

    notes = (ROOT / f"docs/releases/{VERSION}.md").read_text()
    changelog = (ROOT / "CHANGELOG.md").read_text()
    require(f"## {VERSION} " in changelog and f"# {VERSION} " in notes, "Missing release version")
    for name, (directory, _) in MEMBERS.items():
        record = blood_json(workspace, "pkg", "info", name)
        require(record["version"] == VERSION and record["source"] == {"kind": "workspace", "path": directory}
                and f"| `{name}` | {VERSION} | `{directory}` |" in notes, f"Release package mismatch: {name}")
    for name, scope in [("store", "both"), ("shop", "full"), ("catalog", "dsl")]:
        inventory = json.loads((generated / name / ".blood-gql-files.json").read_bytes())
        require(inventory["version"] == 2 and inventory["scope"] == scope and
                inventory["generator"] == inventory["printer"] == 1, f"Release formats changed for {name}")
    for term in (GRAPHQL, "Blood 0.0.20", "generator format 1", "printer format 1", "inventory version 2",
                 "pre-alpha", "Subscription", "incremental delivery", "../dsl-measurements.md", "## Roll back"):
        require(term in notes, f"Release notes missing {term}")
    first, second = [json.loads((ROOT / f"docs/measurements/run-{i}.json").read_bytes()) for i in (1, 2)]
    compare(first, second)
    require(first["source_sha256"] in (ROOT / "docs/dsl-measurements.md").read_text(),
            "Measurement source reference changed")
    print(f"Release {VERSION}: five manifests, generator 1, printer 1, inventory 2 and both measurements checked")

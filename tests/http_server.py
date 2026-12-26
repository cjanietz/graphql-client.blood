"""Stage the pinned server core and its nested HTTP adapter as sibling packages."""

import argparse
import hashlib
import os
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import (HTTP_HASHES, ROOT, SERVER_GRAPHQL, CheckError, cache_packages, check_http_dep, fetch_locked,
                    offline_lock, rejected, require, run)
from interop import SERVER
from reference import PROFILE

FIXTURE = ROOT / "tests/http_server"
CACHE = ROOT / ".blood/http-server"
SOURCES = CACHE / SERVER
URL = "https://github.com/cjanietz/graphql-server.blood.git"


def allowlist():
    sources = {}
    for line in (FIXTURE / "sources.sha256").read_text().splitlines():
        digest, name = line.split()
        require(re.fullmatch(r"(http/)?[a-z][a-z0-9_]*\.blood", name) and name not in sources
                and re.fullmatch("[0-9a-f]{64}", digest), "HTTP server: invalid source allowlist")
        sources[name] = digest
    require({"package.blood", "http/package.blood", "lib.blood", "http/lib.blood"} <= sources.keys(),
            "HTTP server: incomplete source allowlist")
    return sources


def verify_sources(source):
    direct = (ROOT / "tests/server/package.lock").read_text()
    require(f'url: "{URL}"' in direct and f'commit: "{SERVER}"' in direct,
            "HTTP server: direct fixture revision differs")
    revision = source / "revision"
    require(revision.is_file() and not revision.is_symlink() and revision.read_text().strip() == SERVER,
            "HTTP server: cached revision differs")
    allowed = allowlist()
    paths = {str(p.relative_to(source)) for p in source.rglob("*")}
    require(paths == set(allowed) | {"revision", "http"}, "HTTP server: unexpected source tree")
    for name, digest in allowed.items():
        path = source / name
        require(path.is_file() and path.resolve() == source.resolve() / name and
                hashlib.sha256(path.read_bytes()).hexdigest() == digest,
                f"HTTP server: altered source {name}")
    return allowed


def acquire_sources():
    if not SOURCES.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=CACHE) as temp:
            def git(*args):
                try:
                    return subprocess.run(
                        ["git", "-c", "core.hooksPath=/dev/null", *args], cwd=temp, timeout=90,
                        env=dict(os.environ, GIT_TERMINAL_PROMPT="0"), check=True,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE).stdout
                except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
                    raise CheckError(f"HTTP server: git {args[0]} failed for {SERVER}") from error

            print(f"Acquiring HTTP server {SERVER}", flush=True)
            git("init", "--quiet", "--bare")
            git("fetch", "--quiet", "--depth=1", "--no-tags", URL, SERVER)
            commit = git("rev-parse", "--verify", "FETCH_HEAD^{commit}").decode().strip()
            require(commit == SERVER, "HTTP server: fetched revision differs")
            source = Path(temp) / "sources"
            (source / "http").mkdir(parents=True)
            (source / "revision").write_text(commit + "\n")
            for name in allowlist():
                (source / name).write_bytes(git("cat-file", "blob", f"{commit}:{name}"))
            verify_sources(source)
            source.rename(SOURCES)
    verify_sources(SOURCES)


def stage_http_server(dest, fetch=False):
    require(not dest.exists(), "HTTP server: stale workspace")
    if fetch:
        acquire_sources()
    for name in verify_sources(SOURCES):
        part = "graphql_server_http" if name.startswith("http/") else "graphql_server"
        target = dest / part / Path(name).name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SOURCES / name, target)
    for name in ("package.lock", "workspace.blood"):
        shutil.copyfile(FIXTURE / name, dest / name)
    shutil.copytree(FIXTURE / "fixture", dest / "fixture")
    if fetch:
        fetch_locked(dest, "HTTP server")
        cache_packages(dest, CACHE / "pkgs")
    else:
        require((CACHE / "pkgs").is_dir(), "HTTP server: run tests/http_server.py --fetch first")
        shutil.copytree(CACHE / "pkgs", dest / ".blood/pkgs")
    locked = offline_lock(dest)
    pins = {d["name"]: d["rev"] for d in locked}
    require(len(locked) == 5 and pins.pop("graphql", None) == SERVER_GRAPHQL
            and set(pins) == set(HTTP_HASHES),
            "HTTP server: unexpected dependency pins")
    for package in locked:
        if package["name"] != "graphql":
            check_http_dep(package, "HTTP server")
    require((dest / "package.lock").read_bytes() == (FIXTURE / "package.lock").read_bytes(),
            "HTTP server: fixture lock changed")


def acquire_http_server(work):
    stage_http_server(work / "fetch", fetch=True)
    stage_http_server(work / "offline")
    scratch = work / "tampered"
    shutil.copytree(SOURCES, scratch)
    for name, problem in (("revision", "cached revision differs"), ("http/lib.blood", "altered source")):
        path = scratch / name
        original = path.read_bytes()
        path.write_bytes(b"changed")
        with rejected(f"HTTP server: {problem}"):
            verify_sources(scratch)
        path.write_bytes(original)
    print("HTTP server: verified pinned sources, offline restaging and tamper controls")


def build_server(dest, mode):
    stage_http_server(dest)
    run(dest, "blood", "check")
    binary = dest / "serve-profile"
    flag = "--release" if mode == "release" else "--dev"
    run(dest, "blood", "--frozen", "build", "fixture.main", flag, "-o", str(binary))
    require(binary.is_file(), f"HTTP server {mode}: missing executable")
    return binary


def install_schema(dest):
    for name in ("root.graphqls", "posts.graphqls"):
        shutil.copyfile(PROFILE / "schema" / name, dest / name)
    require({p.name for p in dest.iterdir()} == {"root.graphqls", "posts.graphqls"},
            "HTTP server: expected split SDL only")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="populate and check the isolated source and package caches")
    args = parser.parse_args()
    with TemporaryDirectory() as temp:
        if args.fetch:
            acquire_http_server(Path(temp))
        else:
            for mode in ("debug", "release"):
                build_server(Path(temp) / mode, mode)
                print(f"HTTP server {mode}: built")

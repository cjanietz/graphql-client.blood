"""Verify the workspace graph without relocking the contributor's checkout."""

import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import (GRAPHQL, GRAPHQL_HASH, ROOT, SERVER_GRAPHQL, blood_json,
                    offline_lock, rejected, require)

MEMBERS = {
    "graphql_client": ("pkg/runtime", []),
    "graphql_client_codegen": ("pkg/codegen", ["graphql"]),
    "graphql_client_dsl": ("pkg/dsl", ["graphql", "graphql_client"]),
    "graphql_client_http": ("pkg/http", ["graphql_client", "http"]),
    "blood_gql": ("cmd/blood-gql", ["graphql_client_codegen"]),
}


def workspace_files(root):
    """Only direct Blood sources of declared members enter either snapshot."""
    files = ["workspace.blood", "package.lock"]
    for member, _ in MEMBERS.values():
        sources = sorted(p.name for p in (root / member).iterdir()
                         if re.fullmatch(r"[a-z][a-z0-9_]*\.blood", p.name))
        require("package.blood" in sources, f"Missing manifest for {member}")
        for name in sources:
            path = root / member / name
            require(path.is_file() and path.resolve() == root.resolve() / member / name,
                    f"Expected a regular workspace file: {member}/{name}")
        files.extend(f"{member}/{name}" for name in sources)
    return files


WORKSPACE_FILES = workspace_files(ROOT)


def copy_workspace(dest, files=WORKSPACE_FILES):
    for name in files:
        src, target = ROOT / name, dest / name
        require(src.is_file() and src.resolve() == src, f"Expected a regular workspace file: {name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)


def runtime_workspace(dest):
    """A two-member workspace without an external dependency, fixture or grant."""
    copy_workspace(dest, [name for name in WORKSPACE_FILES if name.startswith("pkg/runtime/")])
    (dest / "workspace.blood").write_text('Workspace { members: ["pkg/runtime", "sample"] }\n')
    return dest / "sample"


def dsl_workspace(dest):
    """Stage only the two client libraries and resolve their pinned GraphQL dependency."""
    copy_workspace(dest, [name for name in WORKSPACE_FILES
                          if name.startswith(("pkg/runtime/", "pkg/dsl/")) and not name.endswith("_tests.blood")])
    (dest / "workspace.blood").write_text('Workspace { members: ["pkg/runtime","pkg/dsl","sample"] }\n')
    shutil.copytree(ROOT / ".blood/pkgs", dest / ".blood/pkgs")
    return dest / "sample"


def check_graphql_pin(lock):
    require(f'commit: "{GRAPHQL}"' in lock.read_text(),
            f"workspace: expected GraphQL revision {GRAPHQL}")


def check_permissions(name, info):
    if name == "blood_gql":
        require(info.get("entry") == "blood_gql.main", "blood_gql: missing executable entry")
        require(sorted(info["caps"]) == ["Env", "Fs", "Stdio"] and not info["allow_ffi"],
                "blood_gql: unexpected grants")
    elif name != "graphql_client_http":
        require(not info["caps"] and not info["allow_ffi"], f"{name}: unexpected grants")


def check_workspace(dest):
    copy_workspace(dest)
    # Test the shared Git/workspace allowlist with a disposable member.
    with TemporaryDirectory() as temp:
        probe = Path(temp)
        copy_workspace(probe)
        member = probe / "pkg/codegen"
        (member / ".env").write_text("private")
        (member / "consumer.blood.example").touch()
        (member / ".blood").mkdir()
        (member / ".blood/cache.blood").touch()
        require(workspace_files(probe) == WORKSPACE_FILES, "Unexpected staged sources")
        (member / "linked.blood").symlink_to(member / ".env")
        with rejected("Expected a regular workspace file"):
            workspace_files(probe)
    shutil.copytree(ROOT / ".blood/pkgs", dest / ".blood/pkgs")
    lock = dest / "package.lock"
    check_graphql_pin(lock)
    deps = offline_lock(dest)
    require(sorted(d["name"] for d in deps) == ["graphql", "http", "schedule", "tls", "tls.io"],
            "workspace: unexpected locked dependencies")
    graphql = next(d for d in deps if d["name"] == "graphql")
    require((graphql["rev"], graphql["hash"]) == (GRAPHQL, GRAPHQL_HASH),
            "workspace: GraphQL revision or content hash changed")
    for name, (directory, expected) in MEMBERS.items():
        info = blood_json(dest, "pkg", "info", name)
        require(info["source"] == {"kind": "workspace", "path": directory},
                f"{name}: wrong workspace path")
        require(sorted(info["deps"]) == expected, f"{name}: unexpected dependencies")
        check_permissions(name, info)

    command = dest / "cmd/blood-gql/package.blood"
    original = command.read_text()
    try:
        command.write_text(original.replace(".Stdio]", ".Stdio, .Net]"))
        with rejected("blood_gql: unexpected grants"):
            check_permissions("blood_gql", blood_json(dest, "pkg", "info", "blood_gql"))
    finally:
        command.write_text(original)

    # The server's older parser reports the same package version.
    bad = dest / "parser-only.lock"
    bad.write_text(lock.read_text().replace(GRAPHQL, SERVER_GRAPHQL))
    with rejected("expected GraphQL revision"):
        check_graphql_pin(bad)
    print("Workspace: five members, GraphQL pin, package boundaries and offline lock passed")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check_workspace(Path(temp))

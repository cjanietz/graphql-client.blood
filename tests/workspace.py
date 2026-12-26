"""Verify the workspace graph without relocking the contributor's checkout."""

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


# The Git snapshot and the disposable compiler workspace use exactly these files.
WORKSPACE_FILES = ["workspace.blood", "package.lock"] + [
    f"{member}/{name}" for member, _ in MEMBERS.values() for name in ("package.blood", "lib.blood")
]


def copy_workspace(dest):
    for name in WORKSPACE_FILES:
        src, target = ROOT / name, dest / name
        require(src.resolve() == src, f"Workspace file must not be a symlink: {name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, target)


def check_graphql_pin(lock):
    require(f'commit: "{GRAPHQL}"' in lock.read_text(),
            f"workspace: expected GraphQL revision {GRAPHQL}")


def check_workspace(dest):
    copy_workspace(dest)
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
        if name != "graphql_client_http":
            require(not info["caps"] and not info["allow_ffi"], f"{name}: unexpected grants")

    # The server's older parser reports the same package version.
    bad = dest / "parser-only.lock"
    bad.write_text(lock.read_text().replace(GRAPHQL, SERVER_GRAPHQL))
    with rejected("expected GraphQL revision"):
        check_graphql_pin(bad)
    print("Workspace: five members, GraphQL pin, package boundaries and offline lock passed")


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        check_workspace(Path(temp))

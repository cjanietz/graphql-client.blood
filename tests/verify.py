"""Exercise the M1 workspace, operation paths, isolated server and Git installs."""

import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import (ROOT, CheckError, cache_packages, check_and_lint, fetch_locked,
                    require, run, test_members)
from consumers import verify_consumers
from interop import stage_server, verify_server
from profile import verify_profile
from reference import verify_reference
from workspace import MEMBERS, check_graphql_pin, check_workspace, copy_workspace


@contextmanager
def stage(label):
    print(f"\n== {label} ==")
    try:
        yield
    except (CheckError, OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"FAILED {label}: {error}")


def acquire(work):
    version = run(ROOT, "blood", "-V").strip()
    require(version.split()[:2] == ["blood", "0.0.20"], f"Expected Blood 0.0.20, found {version}")
    print(version)
    dest = work / "fetch"
    copy_workspace(dest)
    check_graphql_pin(dest / "package.lock")
    fetch_locked(dest, "workspace")
    cache_packages(dest, ROOT / ".blood/pkgs")
    stage_server(work / "fetch-server", fetch=True)


def verify(work):
    with stage("Toolchain and locked dependencies"):
        acquire(work)
    with stage("Workspace"):
        workspace = work / "workspace"
        check_workspace(workspace)
        check_and_lint(workspace, "Workspace")
        test_members(workspace, "Workspace", MEMBERS)
    with stage("Reference fixtures"):
        verify_reference()
    for mode in ("debug", "release"):
        with stage(f"Profile {mode}"):
            request = verify_profile(work / mode / "profile", mode)
        with stage(f"Server {mode}"):
            verify_server(work / mode / "server", mode, request)
    with stage("Git consumers"):
        verify_consumers(work / "consumers")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="graphql-client-") as temp:
        verify(Path(temp))
    print("\nAll checks passed in debug and release.")

"""Exercise the workspace, typed consumers, isolated server and Git installs."""

import sys
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from checks import (ROOT, CheckError, cache_packages, check_and_lint, fetch_locked,
                    require, required_suite, run, test_members)
from cli import verify_cli
from codegen import verify_codegen
from consumers import verify_consumers
from dsl import verify_dsl
from dsl_generation import verify_dsl_generation
from example_generation import generate_examples
from http_checks import verify_adapter, verify_offline
from http_loopback import verify_faults, verify_loopback
from http_server import acquire_http_server
from interop import stage_server, verify_server
from operations import verify_operations
from profile import verify_profile
from publication import verify_publication
from reference import verify_reference
from runtime_checks import CONSUMERS, round_trip, verify_runtime_consumer
from typechecks import verify_types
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
    acquire_http_server(work / "fetch-http-server")


def verify(work):
    with stage("Toolchain and locked dependencies"):
        acquire(work)
    with stage("Workspace"):
        workspace = work / "workspace"
        check_workspace(workspace)
        check_and_lint(workspace, "Workspace")
        test_members(workspace, "Workspace", MEMBERS)
    with stage("Runtime contracts"):
        verify_types(work / "typechecks")
        for mode in ("debug", "release"):
            required_suite(workspace, "Runtime", mode, "graphql_client.runtime ", 30)
    for mode in ("debug", "release"):
        with stage(f"HTTP adapter {mode}"):
            verify_adapter(workspace, mode)
    with stage("DSL composition"):
        verify_dsl(work / "dsl", workspace)
    with stage("Schema-only generation and DSL Git consumer"):
        verify_dsl_generation(work / "selectors")
    with stage("Shared generation and runtime-only Git consumers"):
        verify_codegen(work / "codegen")
    with stage("Named operation generation and runtime-only Git consumer"):
        verify_operations(work / "operations")
    with stage("Offline command"):
        verify_cli(work / "cli", work / "codegen/direct", work / "operations/direct", work / "selectors/direct")
    with stage("Publication and rollback"):
        verify_publication(work / "publication", work / "cli")
    with stage("Reference fixtures"):
        verify_reference()
    for mode in ("debug", "release"):
        with stage(f"Generate examples {mode}"):
            generated = generate_examples(work / mode / "examples", mode, work / "cli" / f"blood-gql-{mode}")
        with stage(f"Profile {mode}"):
            request = verify_profile(work / mode / "profile", mode)
        with stage(f"Server {mode}"):
            verify_server(work / mode / "server", mode, request)
        offline = {}
        for name in CONSUMERS:
            with stage(f"{name} consumer {mode}"):
                observed = verify_runtime_consumer(work / mode / name, name, mode, generated)
            with stage(f"{name} server and reply {mode}"):
                round_trip(work / mode / f"{name}-server", mode, name, observed)
            with stage(f"HTTP offline {name} {mode}"):
                proofs = verify_offline(work / mode / f"http-{name}", name, mode, generated)
                offline.update({(name, via): proof for via, proof in proofs.items()})
        with stage(f"HTTP loopback {mode}"):
            client = verify_loopback(work / mode / "http-live", mode, generated, offline)
        with stage(f"HTTP fault peers {mode}"):
            verify_faults(client, mode)
    with stage("Git consumers including HTTP"):
        verify_consumers(work / "consumers", generated=generated)


if __name__ == "__main__":
    with TemporaryDirectory(prefix="graphql-client-") as temp:
        verify(Path(temp))
    print("\nAll checks passed in debug and release.")

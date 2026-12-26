# Contributing

Use Blood **0.0.20**, Clang 16 or newer, Git, Python 3.9 or newer and a POSIX shell. The [CI workflow](.github/workflows/ci.yml) shows how to download and verify the pinned Apple silicon toolchain. The Python checks use only the standard library. Run the commands from the repository root.

## Full verification

```sh
sh tests/verify.sh
```

This is the CI entry point. On a clean checkout it fetches the locked client and server packages into separate caches. It checks dependency resolution, compilation and lint, exercises the runtime, all four original Profile paths and both typed consumers, runs the direct and HTTP server checks and checks five fresh Git installations. It also checks the combined generator, fragment projections, standalone operation replay and unchanged source and fixture bytes. Every execution suite runs in debug and release. A failed stage or an empty required selection stops the run. The temporary builds and observed requests are removed on exit.

The first dependency fetch and new Git consumers can require network access. To prepare the caches separately, use the workspace, direct server, HTTP server and HTML directory fetch commands below. If a download was interrupted, repeat the corresponding fetch.

## Workspace

On a fresh checkout, confirm the compiler version and download the locked workspace dependencies.

```sh
blood -V
blood pkg fetch
```

These checks can then run offline.

```sh
python3 -B tests/workspace.py
blood check
blood --frozen lint
blood --frozen test
blood --frozen test --release
```

The dependency check runs `blood pkg lock --offline` on a temporary copy. It compares the bytes with the checked-in lockfile, checks the package graph and rejects the older GraphQL parser even though it has the same version. The compiler needs an accepted `blood check` result before frozen tests.

Only the HTTP adapter depends on Blood's HTTP package. Blood records transitive grants in the workspace manifest. Every grant path starts at `http`. Keep the runtime independent of GraphQL tooling and use named dependencies between siblings so consumers can install Git subpaths.

For an intentional dependency change, review both GraphQL pins in the generator and DSL manifests, regenerate `package.lock` with `blood pkg lock` and update the matching revision and content checks in [the test helpers](tests/checks.py). Review the lockfile diff before sharing the change.

## Operation generation, schema selectors, shared types and publication

After `blood pkg fetch` and `blood check`, run individual suites from the workspace.

```sh
python3 -B tests/codegen.py
python3 -B tests/operations.py
python3 -B tests/combined.py
python3 -B tests/replay.py
python3 -B tests/cli.py
python3 -B tests/publication.py
```

The first suite embeds the [fixtures](tests/fixtures/codegen/README.md) into a
grant-free generator caller and compiles outputs against a runtime-only Git
installation. Review changes to wire JSON and public API snapshots separately.
The [operations suite](tests/operations.py) counts generator and runtime-only
consumer tests separately in each build. It embeds only the schema and
document buffers, compiles nested files under `generated/shop/operations`
and checks the offline lock. Review [mutation expectations](tests/fixtures/operations/README.md)
independently of generator output.

The combined suite compiles one namespace with operations, DSL selectors,
shared inputs and fragment records. It compares accepted documents and
their ordered syntax with the [reviewed GraphQL.js corpus](tests/fixtures/reference/README.md).
The replay suite saves the final DSL text, imports each document in isolation
and compiles a runtime-only application. Both use the workspace cache.
No JavaScript toolchain or reference download is required.

The [command](cmd/blood-gql/README.md) suite runs executables from disposable
projects, including the [documented examples](pkg/codegen/README.md).
The publication suite wires a failure-injecting writer into a temporary copy
of the entry point, exercises staging and rollback, then rehearses manual recovery.
The normal command never reads a test switch.

The full verifier also compares CLI output with its in-memory equivalent
for SDL and JSON, including operations, selectors, combined targets and shared types in all three modes.
The CLI checks run with an empty `PATH` from outside the fixture directory.
The publication suite verifies full inventory promotion, shared-only checks,
operation, selector and fragment removal, nested symlinks, late failures and backup recovery.
Use the [promotion and recovery procedure](cmd/blood-gql/README.md#upgrade-from-shared-files)
to rehearse a change in a disposable project. Retain the previous consumer and
matching inventory until the full check and application tests pass.
It checks debug and release suite counts,
forces empty selections and verifies the suite name and mode on failure.
Keep `graphql_client_codegen` grant-free. Only `blood_gql` receives the three
command grants, `Env`, `Fs` and `Stdio`. Neither needs FFI.

## Offline HTTP adapter

After `blood pkg fetch`, run the [adapter checks](tests/http_checks.py) from a populated cache.

```sh
blood check
python3 -B tests/http_checks.py
```

This runs the request, GET, response and adapter suites plus four generated
Profile callers in debug and release. It needs no server or listening socket.
The [test-only host](tests/http_client/offline_tests.blood) runs each operation
with recording and HTTP stubs and exports the actual sent request, reply
and decoded fields. Each build checks all four against the independent Profile expectations,
including changed variables, a nested extension and a missing alias. An empty
test selection fails even if the other consumer passed. The original
runtime-only and projection applications keep their grant-free manifests.

## HTTP loopback

After fetching the client packages, prepare the independent HTTP server fixture once.

```sh
python3 -B tests/http_server.py --fetch
python3 -B tests/http_loopback.py
```

Repeat the second command offline. No sibling repository or running service
is needed. The [staging helper](tests/http_server.py) uses the same full Git
commit as the [direct server fixture](tests/interop.py). The nested HTTP
adapter and the root server must be sibling workspace members on Blood
0.0.20. Acquisition extracts only the [listed sources](tests/http_server/sources.sha256)
from that commit into `.blood/http-server/`. Every staging pass checks those
hashes and the revision before installing the [dedicated lock](tests/http_server/package.lock)
with the server's own GraphQL pin. The acquisition check damages disposable
copies to verify rejection. For an intentional upgrade, update both server
pins, review the allowlist and hashes from the new commit and verify both locks.

Only the fixture server and test callers opt into the HTTP package's Clock,
Fs, Net, Process, Random and Scheduler dependencies and its schedule and TLS
grants. Test file access records the independent observations. Only the live
client executable enables cleartext and private addresses for the hard-coded
loopback host. A default provider must refuse it. A numeric port comes from
the listener's readiness file. The server runs with just the split SDL in
its working directory.

The [loopback checks](tests/http_loopback.py) require fresh recording, stub
and live evidence for each generated caller in both builds. Six observations
cover the standalone targets and another six cover the combined factory and
projection. The verifier allocates an independent identity per build, caller
and provider. The checks delete, exchange, alter and replay observations, then force startup, timeout and
assertion failures to check cleanup. The [fault peers](tests/http_peers.py)
test malformed JSON, framing, chunked overflow, cross-origin redirects, a
dropped GET, receipt-triggered cancellation, a slow body and two interrupted
writes. Both combined callers also send generated Profile and UpdateUser
requests to the cancellation, malformed reply and lost-write peers. The write count is flushed to disk before the reply is dropped or
withheld. The harness enforces a ten-second client deadline and removes
the scratch directories, listeners and processes on exit.

## Getting started and the HTML directory

After fetching the workspace dependencies, run the [README](README.md) commands
or check the guide and [directory](examples/directory/README.md) independently.

```sh
python3 -B tests/directory.py --fetch
python3 -B tests/getting_started.py
python3 -B tests/directory.py
```

The guide runner stages a new checkout and executes the documented shell
blocks after acquisition. It checks every generated path and byte against
the examples, exercises all three modes and rejects stale instructions.
The two HTTP package installations run the README stub with dummy credentials.

The directory fetch primes separate HTML and server caches. Its [example
lock](examples/directory/package.lock) pins the HTML dependency. The test
runs the generated named request through a recorder, checks both server
replies and verifies that the page exposes neither partial data nor private
error details. The application stays grant-free. Only the exchange tests
receive file access. No adjacent HTML checkout is needed.

## Runtime and typed consumers

After `blood check`, exercise the [runtime](pkg/runtime/README.md) directly. The separate type checks compile a downstream reader, then verify the compiler rejects a mismatched model and explicit null for a defaulted non-null input.

```sh
python3 -B tests/typechecks.py
python3 -B tests/dsl.py
python3 -B tests/dsl_generation.py
blood --frozen test --dev -k 'graphql_client.runtime '
blood --frozen test --release -k 'graphql_client.runtime '
```

The [DSL suite](tests/dsl.py) installs a fresh, grant-free downstream package.
It checks the [reader contract](pkg/dsl/README.md), same-parent composition,
type errors and independent package and consumer counts in both builds.
The [generation suite](tests/dsl_generation.py) compiles nested selectors
from SDL and strict JSON, runs the DSL guide examples, rejects invalid
callers and counts schema loads and prints in a separate test build.
Run `python3 -B tests/benchmark_structure.py` for the same untimed checks
as CI on 8- and 128-node rings. The [offline benchmark](docs/dsl-measurements.md)
measures all three modes separately. CI never requires a particular throughput.

Each of these commands stages one [producer](examples/) with the shared test host and runs it in both build modes.

```sh
python3 -B tests/runtime_checks.py named
python3 -B tests/runtime_checks.py projection
```

The generator runs separately with the [named configuration](examples/graphql-client.json)
or [selectors](examples/selectors.json). Only generated Blood sources reach
the application. The named consumer uses the runtime alone. The projection
installs the DSL and uses the schema embedded in its generated files.
Neither consumer gets schema inputs, operation files or the expected JSON.
Only the fixture host has filesystem
access for its tests. It records the actual prepared requests in its own
`exchange` directory. The outer verifier checks the reference digest and
changed bindings, including the integer page size. A missing generated file
or an empty required suite fails with its stage and build mode.

Add `--server` to either command for the round trip. For example, `python3 -B tests/runtime_checks.py projection --server` runs the projection, executes its recorded request in a fresh server directory and decodes that server's reply with the projection reader. The checks reject missing, stale and altered handoffs. The independent Profile tests below keep their own output directory.

## Profile integration

After fetching the workspace dependencies, run the [reference fixture](tests/fixtures/profile/README.md) checks and both build modes.

```sh
python3 -B tests/reference.py
python3 -B tests/profile.py
```

The test host runs in a temporary workspace with access to the schema and operation files. The outer verifier owns the expected JSON. Each build writes its own observations for SDL or strict introspection paired with indexed files or a constructed document. The verifier compares all four, checks the ordering, variable and alias controls, then copies the observed SDL and indexed-files request to that build's `request.json`. A stale handoff or a mismatch fails verification. Only a successful run supplies the server input. Scratch files are removed when the command exits.

## Standalone server check

After `blood pkg fetch`, acquire the server's locked packages, then run the integration checks.

```sh
python3 -B tests/interop.py --fetch
python3 -B tests/interop.py
```

The second command includes the Profile tests. It uses separate debug and release workspaces and needs no running endpoint. The server at `b80c201` pins GraphQL at `95299a0`, while the client uses `f5f2c9b`. Both GraphQL packages report version 0.1.0. Keep [the server lockfile](tests/server/package.lock) separate. The fetch step populates `.blood/server/pkgs` for offline use.

Only the observed request and two SDL files pass to the server package. Its resolver records the received arguments. The outer verifier compares those values, the server's query digest and response JSON with the checked-in expectations. It also checks that a missing or altered request cannot reach execution.

## Git consumers

Run all five installations with `python3 -B tests/consumers.py`. The script makes a temporary Git repository from the current workspace sources, including uncommitted changes. It sets `BLOOD_PKG_ALLOW_LOCAL=1` only for the child processes that install and check that trusted local snapshot. Leave this setting out of your shell profile and Git configuration.

The three grant-free examples each start in an empty directory outside this workspace with a package named `sample`, an empty `caps` list and a `lib.blood` containing `namespace sample`. For a published revision, set `REPO` to the HTTPS Git URL and `REV` to the full commit hash. Run the first command for the runtime, the second for the DSL, or both for a combined install.

```sh
blood pkg add "$REPO" --rev="$REV" --name=graphql_client --path=pkg/runtime
blood pkg add "$REPO" --rev="$REV" --name=graphql_client_dsl --path=pkg/dsl
```

The runtime locks one dependency. Its consumer runs the encoder, custom
transport, recorder, generated Profile and UpdateUser examples and a generated
Save mutation with local date codecs. It uses inline replies with no filesystem
grants. The DSL and combined examples each lock three, with a single copy of
the runtime alongside the DSL and GraphQL. Both run the two Profile
projections, invalid alias, UpdateUser and a Save mutation using local codecs.
The combined install also runs the [single-target examples](examples/combined.blood.example)
with the [mapped scalar](examples/combined-dates.blood.example). First-time
installs can download GraphQL. Each consumer runs its package tests in debug and release, resolves
the lockfile offline, checks the bytes and repeats both builds. To check a
published client, run `python3 -B tests/consumers.py --published "$REPO" "$REV"`
from a clean checkout at the exact full commit. That mode uses a fresh
installation cache and disables the local Git permission. It checks any
advertised tag and prints the five-installation JSON evidence only after
all checks pass. Keep the report outside the checkout. See the [release
procedure](docs/releases/0.1.0.md#verify-the-candidate) for the other checks.

The [HTTP application](examples/http.blood.example) uses its own
[manifest](examples/http-package.blood.example). It locks six dependencies
and runs a [generated Profile](examples/http-named.blood.example). The
[combined HTTP application](examples/http-combined.blood.example) adds
the DSL and GraphQL for a total of eight. It uses both the factory and
a reusable fragment. The local check runs after
the workspace fetch and the first three installs have populated the Git
mirrors. It creates its first lock with `--offline` to avoid refreshing
Blood's release tag over the network. The runtime and adapter
must come from the same commit. The other four packages are Blood's `http`,
`schedule`, `tls` and `tls.io`. Only `graphql_client_http` and `http` receive
the full HTTP capability list. The application grants `schedule` Clock,
`tls` Fs and `tls.io` Fs and Net through `http`. The install check compares
source URLs, paths, revisions, hashes and grants, runs the stub in both
builds, requires a byte-identical offline lock and repeats the tests.

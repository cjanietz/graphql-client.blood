# GraphQL Client for Blood

Generate a typed client from a GraphQL schema and query files, build a query
in Blood, or use both approaches in one namespace. Every path produces a
`graphql_client.Operation<T,R>`. The same transport can execute a file
operation and a selection built at runtime.

| Mode | Inputs | Application packages | Start here |
| --- | --- | --- | --- |
| `operations` | Schema and named documents | `graphql_client` | [Query](examples/named.blood.example) and [mutation](examples/mutation.blood.example) |
| `dsl` | Schema alone | `graphql_client_dsl` brings the runtime and GraphQL | [Selection](examples/projection.blood.example) and [mutation](examples/selection-mutation.blood.example) |
| `both` | Schema and named documents | `graphql_client` and `graphql_client_dsl` | [Factory, reusable fragment, mutation and mapped scalar](examples/combined.blood.example) |

## Get the client

```sh
git clone https://github.com/cjanietz/graphql-client.blood.git
cd graphql-client.blood
```

To use the client in an existing Blood project, follow the
[commit-pinned installation guide](docs/releases/0.1.0.md#install-by-commit).
Build the generator and install the client packages at the same revision.

## Run the examples

Use Blood **0.0.20**, Clang 16 or newer, Git and a POSIX shell. Run the
commands from the repository root. The examples use the checked-out
libraries and recorded replies.
Build the [generator](cmd/blood-gql/README.md) once.

```sh
blood pkg fetch
blood check
demo=$(mktemp -d "${TMPDIR:-/tmp}/blood-example.XXXXXX")
blood --frozen build blood_gql.main --release -o "$demo/blood-gql"
```

In the same shell, create three independent projects, generate and check
the sources, then execute queries and mutations against recorded replies.
No server, credentials or further downloads are needed.

```sh
(
    set -eu
    for mode in operations dsl both; do
        project="$demo/$mode"
        sh examples/new-project.sh "$project" "$mode"
        "$demo/blood-gql" generate --config "$project/sample/graphql-client.json"
        "$demo/blood-gql" check --config "$project/sample/graphql-client.json"
        (
            cd "$project"
            blood pkg lock --offline
            blood check
            blood --frozen test --dev -k 'sample.'
            blood --frozen test --release -k 'sample.'
        )
    done
)
```

The [setup script](examples/new-project.sh) copies just the selected client
packages, application sources and inputs into a new workspace. It refuses to
overwrite an existing project. Keep the temporary directory while you explore.
Look under `$demo/both/sample/generated/store` for `operations/profile.blood`,
`dsl/api.blood` and `fragments/user_fields.blood`. The workspace's only
external dependency is GraphQL. The operations project has none.

To use your own schema, copy the [operation](examples/graphql-client.json),
[DSL](examples/selectors.json) or [combined](examples/combined.json)
configuration. Paths are relative to the configuration file. Use split SDL
or one saved introspection result. For `dsl`, omit `documents`. Point the
output at a directory the generator owns. Run the same `generate` and
`check` commands after editing the inputs. A read-only check exits 0 when
current, 1 for drift and 2 for an error. Commit the generated sources with
their `.blood-gql-files.json` inventories.

## Choose the result type

A file operation exposes records for just the selected fields. In
[Profile](tests/fixtures/profile/operations/profile.graphql) the alias
`label: nickname` becomes `user.label`. The compiler checks the variable
types. The generated readers distinguish a skipped field, a nullable value
and a malformed reply.

```blood
let op = store.profile(.{ id: "42", first: 3 })?
let response = graphql_client.execute(op)?
let data = graphql_client.require_data(response)?
```

Build a [schema API](pkg/dsl/README.md) once and reuse it. With `both`, a
[fragment](tests/fixtures/combined/operations/fragments/user_fields.graphql)
also becomes a typed selector. This query returns an optional
`store.UserFieldsFragment`. The spread belongs to the `User` scope and
`first` is a required integer. Repeated spreads share one definition in
the final document.

```blood
let api = store.Api.new()?
let op = api.query("Card") { q => q.user(.{ id: "42" }) { u =>
    u.spread_user_fields(.{ first: 3 })
} }?
let response = graphql_client.execute(op)?
let card: Option<store.UserFieldsFragment> = graphql_client.require_data(response)?.to_owned()
```

The combined example also sends a typed patch and maps `DateTime` through
[local codecs](examples/combined-dates.blood.example). For a complete view
built from generated data, run the [HTML directory](examples/directory/README.md).
See [generation options](pkg/codegen/README.md) and the [design guide](docs/client-design.md)
for limits and the steps to save a DSL operation as a query file.

## Supply a transport

The [runtime](pkg/runtime/README.md) and the [DSL](pkg/dsl/README.md) need
no host grants. Provide a `graphql_client.Transport` around `execute`.
A [custom provider](examples/adapter.blood.example) can use the checked
request body with an existing networking stack. You can also
[encode](examples/encoder.blood.example) and decode separately.

```blood
provide { Memory(true) } {
    let reply = graphql_client.execute(greeting()?)?
    assert graphql_client.require_data(reply)? == "Hello Ada"
}
```

For HTTP, install the [optional adapter](pkg/http/README.md) and Blood's
`http` package using the [scoped grants](examples/http-package.blood.example).
Only the HTTP chain gets host capabilities. The [authenticated stub](examples/http-combined.blood.example)
uses a dummy bearer token and inspects the actual header and JSON body.
Supply credentials at execution time and keep them out of source, generated
files and logs.

```blood
provide {
    http.Client.Stub(move stub),
    http.Client.Bearer(token.clone()),
    graphql_client_http.Adapter(.{ endpoint: "https://example.test/graphql" })
} {
    let reply = graphql_client.execute(op)?
    assert reply.errors.is_empty()
}
```

**Blood 0.0.20's native TLS is pre-alpha and unaudited. Do not use it in
production.** Supply an application transport or a vetted fetch provider.
The adapter defaults to POST. Use a single-attempt provider. A timeout,
cancellation or lost response after a mutation can leave the outcome unknown.
Reconcile the server state before considering another write.

Inspect `response.data` and `response.errors` together for partial success.
Use `require_data` to reject any GraphQL errors or absent or null root data.
Since M6, exhaustive transport matches need `Rejected { reason, status }`
and `ReplyTooLarge`. The latter maps to `Error.Limit(.ReplyBytes)` during
execution. See the [migration guide](pkg/runtime/README.md#migrating-transport-error-matches).

## Migrate a target to both modes

1. Save the existing configuration, generated tree, inventory and dependency
   lock together. Use the same client revision for the generator and packages.
2. Add the DSL to an operations project. For a DSL project, add named documents
   and a direct runtime dependency. Map custom scalars across the full schema.
   Review the schema names and defaults embedded in the application.
3. Set `mode` to `both` while keeping the target name, namespace and output path.
   Run a full `check` and inspect the drift. File operations keep naming priority.
   New schema declarations and DSL helpers may gain suffixes.
4. Resolve conflicts, run `generate`, run a full `check` again and compile your
   existing callers. The version 2 inventory owns the shared files, operations,
   selectors and fragments. A `--shared-only` check covers only the shared subset.
5. For rollback, restore the saved sources, inventory, configuration and
   dependencies together. Use a separate output directory to narrow a target.
   Follow the [promotion and recovery rehearsal](cmd/blood-gql/README.md#promote-operations-to-combined-output)
   before changing a shared tree.

## Release status

Version **0.1.0** is a release candidate. Check the
[GitHub Actions results](https://github.com/cjanietz/graphql-client.blood/actions/workflows/ci.yml)
for the commit you plan to use. The [release notes](docs/releases/0.1.0.md)
cover installation, compatibility and rollback. See the [changelog](CHANGELOG.md)
and [candidate checklist](docs/releases/candidate-report.md) before release.

## Verify the workspace

Use Python 3.9 or newer and follow [Contributing](CONTRIBUTING.md) to run
the [offline measurements](docs/dsl-measurements.md) or check individual suites.
Full verification acquires the locked dependencies, runs both builds, tests
five Git installations and exercises an isolated server and HTTP fault peers.

```sh
sh tests/verify.sh
```

The client supports queries and mutations. Subscription transports, incremental
delivery and persisted-query negotiation are outside this release.
The test fixtures adapt examples from [graphql.blood](https://github.com/cjanietz/graphql.blood),
[graphql-server.blood](https://github.com/cjanietz/graphql-server.blood)
and [html.blood](examples/directory/README.md) under the [MIT license](LICENSE).

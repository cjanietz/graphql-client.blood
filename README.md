# GraphQL Client for Blood

A Blood client for typed GraphQL queries and mutations. Generate selectors
from a schema to build queries in Blood, or generate named operations from
GraphQL files. Both produce the same runtime `Operation<T,R>`.

## Milestone 6 · HTTP transport

Supply the optional [HTTP adapter](pkg/http/README.md) at the point of
execution. The same call accepts a generated named operation or a projection.
Both use POST by default and preserve partial data alongside GraphQL errors.
Install the providers in `main` or a `test` after building the operation.

```blood
provide {
    http.ClientFetch(http.ClientFetchConfig.default()),
    http.Client.Bearer(token),
    graphql_client_http.Adapter(.{ endpoint: "https://api.example.com/graphql" })
} {
    let response = graphql_client.execute(op)?
}
```

Start with the [runnable stub example](examples/http.blood.example) and its
[package manifest](examples/http-package.blood.example). The [adapter guide](pkg/http/README.md)
explains required host services, single-attempt providers, opt-in GET, byte
limits and cancellation. Blood 0.0.20's native TLS is pre-alpha and
unaudited. Do not use it in production. Existing transports can keep their
`send` signature and [extend exhaustive error matches](pkg/runtime/README.md#migrating-transport-error-matches).

## Schema selectors

The [DSL generator](pkg/dsl/README.md) accepts split SDL or one saved
introspection result. Set `mode` to `"dsl"`, omit `documents` and install
`graphql_client_dsl` in your application. Build the API once and reuse it.

```blood
let api = catalog.Api.new()?
let profile = api.query("Profile") { q =>
    q.user(.{ id: "42" }) { u =>
        catalog.select3(
            u.name(),
            u.nickname("label"),
            u.posts(.{ first: 3 }) { p => p.title() }
        )
    }
}?
let name = api.query("Name") { q => q.user(.{ id: "42" }) { u => u.name() } }?
```

The [projection example](examples/projection.blood.example) reads
`Option<(str, Option<str>, Vec<str>)>` and `Option<str>` from the two
operations. It also shows an invalid alias failing before dispatch.
The [mutation example](examples/selection-mutation.blood.example) uses
`api.mutation` and a typed patch. Values travel as variables.

Generated files embed a validation schema with type names, fields and
defaults. Review those public details before distributing a binary.
The application needs no schema files, generator, endpoint or host grants
to build operations or decode replies.

## Named operations

The [offline generator](pkg/codegen/README.md) accepts split SDL or one saved
introspection result. It validates all operations and fragments together, then
prints each query or mutation with just the fragments it uses. This mode
requires only `graphql_client` and your scalar codecs in the application.

```blood
let op = shop.profile(.{ id: "42", first: 3 })?
let response = graphql_client.execute(op)?
let data = graphql_client.require_data(response)?
```

The [Profile example](examples/named.blood.example) exposes `user.label` for
the alias `label: nickname`. The [UpdateUser example](examples/mutation.blood.example)
clears a nickname while explicitly sending a blank note and a false flag.
The compiler checks required variables and selected fields. Generated readers
distinguish skipped selections, null values and malformed replies.

## Generate and check

Build the [command](cmd/blood-gql/README.md) from the workspace root.

```sh
blood pkg fetch
blood check
blood --frozen build blood_gql.main --release -o /tmp/blood-gql
```

Run the [selectors](examples/selectors.json) and [named operations](examples/graphql-client.json)
in a disposable project. Use the same commands with your own
[configuration](pkg/codegen/README.md#version-1-configuration).

```sh
project=$(mktemp -d)
cp examples/graphql-client.json examples/selectors.json "$project/"
cp -R tests/fixtures/profile tests/fixtures/operations "$project/"
/tmp/blood-gql generate --config "$project/selectors.json"
/tmp/blood-gql check --config "$project/selectors.json"
/tmp/blood-gql generate --config "$project/graphql-client.json"
/tmp/blood-gql check --config "$project/graphql-client.json"
python3 -B tests/consumers.py
```

`check` is read-only and returns 1 for drift or 2 for an error. Review and
commit the generated sources with their ownership inventory. Filter by
`--target catalog` or `--target changes` for selectors and `--target shop`
or `--target edits` for named operations. The final command runs the examples
in fresh Git consumers with recording and stub transports. The optional
`--shared-only` flag generates shared conversions for `operations`, `dsl`
or `both`. Full `both` generation, subscriptions and incremental delivery
remain outside this milestone.

## Runtime

The [public runtime](pkg/runtime/README.md) runs named queries and mutations with any application-supplied transport. It encodes a checked request, sends once and decodes typed data alongside GraphQL errors. Applications with an existing networking stack can call `encode_request` and `decode_response` separately. The runtime has no package dependencies or host grants.

The generated [named operation](examples/named.blood.example) returns `shop.ProfileData`.
The independent [typed projection](examples/projection.blood.example) builds and validates
a detached selection against the schema and returns `Option<(str, Option<str>, Vec<str>)>`.
Both use the same call pattern.

```blood
provide { graphql_client.Recording([.Ok(move reply)]) } {
    let response = graphql_client.execute(op)?
    check_ada(graphql_client.require_data(response)?)
}
```

Use `response.data` and `response.errors` directly when partial results are useful. See the [standalone encoder](examples/encoder.blood.example) and [custom adapter](examples/adapter.blood.example) for runnable examples. The [design](docs/client-design.md) covers the operation generator, schema-wide DSL and HTTP adapter.

| Package | Role |
| --- | --- |
| [`graphql_client`](pkg/runtime/) | Runtime for typed operations, with only the Blood standard library |
| [`graphql_client_codegen`](pkg/codegen/) | Offline schema and operation analysis for generation |
| [`graphql_client_dsl`](pkg/dsl/) | Selection construction using the runtime and shared GraphQL library |
| [`graphql_client_http`](pkg/http/README.md) | Optional HTTP adapter |
| [`blood_gql`](cmd/blood-gql/) | Command for file discovery, checking and generation |

## Verify the workspace

Use Blood 0.0.20. See [Contributing](CONTRIBUTING.md) for the toolchain and dependency setup.

```sh
sh tests/verify.sh
```

Verification compiles full and shared output in runtime-only, DSL-only and combined Git consumers,
checks the separate HTTP install and exercises CLI drift, promotion, ownership and rollback.
Both typed consumers run Profile over recording, HTTP stubs and a real isolated
loopback server. Fault tests cover lost mutation replies and interrupted reads.
No running endpoint or adjacent source repositories are required.

The test fixtures adapt examples from [graphql.blood](https://github.com/cjanietz/graphql.blood) and [graphql-server.blood](https://github.com/cjanietz/graphql-server.blood). See [LICENSE](LICENSE) for their MIT notice.

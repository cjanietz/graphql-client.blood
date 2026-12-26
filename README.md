# GraphQL Client for Blood

A Blood client for two ways of writing GraphQL operations. The planned generator will turn checked-in queries into named models or generate a typed selection DSL from the entire schema.

## Milestone 2

The [public runtime](pkg/runtime/README.md) runs named queries and mutations with any application-supplied transport. It encodes a checked request, sends once and decodes typed data alongside GraphQL errors. Applications with an existing networking stack can call `encode_request` and `decode_response` separately. The runtime has no package dependencies or host grants.

Two handwritten examples exercise the same API. The [named operation](examples/named.blood.example) embeds a finalized query and returns `ProfileData`. The [typed projection](examples/projection.blood.example) builds and validates a detached selection against the schema and returns `Option<(str, Option<str>, Vec<str>)>`. Both use the same call pattern.

```blood
provide { graphql_client.Recording([.Ok(move reply)]) } {
    let response = graphql_client.execute(op)?
    check_ada(graphql_client.require_data(response)?)
}
```

Use `response.data` and `response.errors` directly when partial results are useful. See the [standalone encoder](examples/encoder.blood.example) and [custom adapter](examples/adapter.blood.example) for runnable examples. The [design](docs/client-design.md) covers the planned generators, schema-wide DSL, command and HTTP adapter.

| Package | Role |
| --- | --- |
| [`graphql_client`](pkg/runtime/) | Runtime for typed operations, with only the Blood standard library |
| [`graphql_client_codegen`](pkg/codegen/) | Offline schema and operation analysis for generation |
| [`graphql_client_dsl`](pkg/dsl/) | Selection construction using the runtime and shared GraphQL library |
| [`graphql_client_http`](pkg/http/) | Optional HTTP adapter |
| [`blood_gql`](cmd/blood-gql/) | Command for file discovery, checking and generation |

## Verify the workspace

Use Blood 0.0.20. See [Contributing](CONTRIBUTING.md) for the toolchain and dependency setup.

```sh
sh tests/verify.sh
```

Verification compares file and hand-built operations against SDL and saved introspection JSON. An isolated server executes the recorded Profile requests, and both typed consumers read the replies. Git installation checks run outside the workspace. No running endpoint or adjacent source repositories are required.

The test fixtures adapt examples from [graphql.blood](https://github.com/cjanietz/graphql.blood) and [graphql-server.blood](https://github.com/cjanietz/graphql-server.blood). See [LICENSE](LICENSE) for their MIT notice.

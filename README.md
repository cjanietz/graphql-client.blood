# GraphQL Client for Blood

A Blood client for typed GraphQL queries and mutations. Generate shared inputs,
enums and scalar conversions from checked-in operations or the whole schema.

## Milestone 3 · Shared generation

The [offline generator](pkg/codegen/README.md) accepts split SDL or one saved
introspection result. Choose `operations` for types used by checked queries and
mutations, `dsl` for the application schema, or `both` for schema coverage with
operation validation and stable operation-facing names.

Build the [command](cmd/blood-gql/README.md) from the workspace root.

```sh
blood pkg fetch
blood check
blood --frozen build blood_gql.main --release -o /tmp/blood-gql
```

In the directory containing your [version 1 configuration](pkg/codegen/README.md#version-1-configuration),
generate the `shop` target and check all configured targets.

```sh
/tmp/blood-gql generate --shared-only --config graphql-client.json --target shop
/tmp/blood-gql check --shared-only
```

`check` is read-only and returns 1 for drift or 2 for an error. Review and
commit the generated sources with their ownership inventory. Generated code
depends only on the runtime and your configured scalar functions. Shared output
is the available scope in M3. Operation factories, response models and typed
DSL selectors are planned separately.

## Runtime

The [public runtime](pkg/runtime/README.md) runs named queries and mutations with any application-supplied transport. It encodes a checked request, sends once and decodes typed data alongside GraphQL errors. Applications with an existing networking stack can call `encode_request` and `decode_response` separately. The runtime has no package dependencies or host grants.

Two handwritten examples exercise the same API. The [named operation](examples/named.blood.example) embeds a finalized query and returns `ProfileData`. The [typed projection](examples/projection.blood.example) builds and validates a detached selection against the schema and returns `Option<(str, Option<str>, Vec<str>)>`. Both use the same call pattern.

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
| [`graphql_client_http`](pkg/http/) | Optional HTTP adapter |
| [`blood_gql`](cmd/blood-gql/) | Command for file discovery, checking and generation |

## Verify the workspace

Use Blood 0.0.20. See [Contributing](CONTRIBUTING.md) for the toolchain and dependency setup.

```sh
sh tests/verify.sh
```

Verification compiles shared sources in a runtime-only Git consumer and checks CLI drift, ownership and recovery. An isolated server executes the recorded Profile requests, and both typed consumers read the replies. Git installation checks run outside the workspace. No running endpoint or adjacent source repositories are required.

The test fixtures adapt examples from [graphql.blood](https://github.com/cjanietz/graphql.blood) and [graphql-server.blood](https://github.com/cjanietz/graphql-server.blood). See [LICENSE](LICENSE) for their MIT notice.

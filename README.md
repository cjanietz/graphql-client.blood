# GraphQL Client for Blood

A Blood client for typed GraphQL queries and mutations. Generate a factory,
variables, selected result records and a reader for each named operation.
The application needs only `graphql_client` and its configured scalar codecs.

## Milestone 4 · Named operations

The [offline generator](pkg/codegen/README.md) accepts split SDL or one saved
introspection result. It validates all operations and fragments together, then
prints each query or mutation with just the fragments it uses.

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

Build the [command](cmd/blood-gql/README.md) from the workspace root.

```sh
blood pkg fetch
blood check
blood --frozen build blood_gql.main --release -o /tmp/blood-gql
```

Run the [example configuration](examples/graphql-client.json) in a disposable
project, or use these same commands in your own [configured project](pkg/codegen/README.md#version-1-configuration).

```sh
project=$(mktemp -d)
cp examples/graphql-client.json "$project/"
cp -R tests/fixtures/profile tests/fixtures/operations "$project/"
/tmp/blood-gql generate --config "$project/graphql-client.json"
/tmp/blood-gql check --config "$project/graphql-client.json"
python3 -B tests/consumers.py
```

`check` is read-only and returns 1 for drift or 2 for an error. Review and
commit the generated sources with their ownership inventory. Filter by
`--target shop` or `--target edits`. The final command runs both examples
in a fresh Git consumer with a recording transport. The optional
`--shared-only` flag generates shared conversions for `operations`, `dsl`
or `both`. The schema-wide DSL emitter remains planned.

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
| [`graphql_client_http`](pkg/http/) | Optional HTTP adapter |
| [`blood_gql`](cmd/blood-gql/) | Command for file discovery, checking and generation |

## Verify the workspace

Use Blood 0.0.20. See [Contributing](CONTRIBUTING.md) for the toolchain and dependency setup.

```sh
sh tests/verify.sh
```

Verification compiles full and shared output in runtime-only Git consumers and
checks CLI drift, promotion, ownership and rollback. An isolated server executes
the recorded Profile requests, and both typed consumers read the replies.
No running endpoint or adjacent source repositories are required.

The test fixtures adapt examples from [graphql.blood](https://github.com/cjanietz/graphql.blood) and [graphql-server.blood](https://github.com/cjanietz/graphql-server.blood). See [LICENSE](LICENSE) for their MIT notice.

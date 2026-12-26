# GraphQL Client for Blood

A Blood client for two ways of writing GraphQL operations. The planned generator will turn checked-in queries into named models or generate a typed selection DSL from the entire schema.

## Milestone 1

This checkout establishes the package boundaries and an executable reference for `Profile`. The tests compare operations from files and hand-built syntax trees against both SDL and saved introspection JSON. A separately installed server executes the observed request.

The packages currently contain no public execution API. Code generation, the DSL, the command and network transport are planned for later milestones.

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

Verification uses local fixtures and isolated Git consumers. It needs no running endpoint or adjacent source repositories.

The test fixtures adapt examples from [graphql.blood](https://github.com/cjanietz/graphql.blood) and [graphql-server.blood](https://github.com/cjanietz/graphql-server.blood). See [LICENSE](LICENSE) for their MIT notice.

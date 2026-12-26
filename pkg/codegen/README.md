# Shared GraphQL generation

`graphql_client_codegen` has no host grants. Embed it with `read_config(text)?` to obtain a
`Vec<Selection>` or construct a `Target` directly. A selection pairs its target with unresolved
schema patterns, document patterns and an output path. Supply the actual buffers to
`generate(target, sources)`. Names are unique logical labels used for diagnostics, so they
can describe editor buffers that have never been saved.

```blood
let target = graphql_client_codegen.Target { name: "shop", ns: "app.shop", mode: .Dsl }
let sources = graphql_client_codegen.Sources {
    schema: .Sdl([.{ name: "editor.graphqls", text: "type Query { id: ID! }" }])
}
let result = graphql_client_codegen.generate(target, sources)
```

`Sources.schema` also accepts `.Snapshot(.{ name: "api.json", text: snapshot })`.
For `.Operations` and `.Both` set `documents` to a nonempty vector of named buffers.
`.Ok(Generation)` owns ordered `files` with relative paths and UTF-8 text plus `notices`.
`.Err(Report)` owns diagnostics and a truncation flag. Neither result borrows a source.
Only the command resolves paths and writes files.

## Version 1 configuration

Place `graphql-client.json` at the project root. Each example below works with the
[Profile fixture](../../tests/fixtures/profile/README.md) as the project root.

Generate only the types used by executable files against split SDL.

```json
{
  "version": 1,
  "targets": [
    {
      "name": "shop",
      "namespace": "app.shop",
      "mode": "operations",
      "schema": ["schema/*.graphqls"],
      "documents": ["operations/**/*.graphql"],
      "out": "generated/shop"
    }
  ]
}
```

Cover the application schema from a saved introspection result. No documents are required.

```json
{
  "version": 1,
  "targets": [
    {
      "name": "admin",
      "namespace": "app.admin",
      "mode": "dsl",
      "schema": ["schema/introspection.json"],
      "snapshotMode": "strict",
      "out": "generated/admin"
    }
  ]
}
```

Share input files across targets with independent namespaces and output directories.

```json
{
  "version": 1,
  "targets": [
    {
      "name": "shop",
      "namespace": "app.shop",
      "mode": "both",
      "schema": ["schema/*.graphqls"],
      "documents": ["operations/**/*.graphql"],
      "out": "generated/shop",
      "limits": { "operations": 32, "issues": 20 }
    },
    {
      "name": "admin",
      "namespace": "app.admin",
      "mode": "dsl",
      "schema": ["schema/*.graphqls"],
      "out": "generated/admin",
      "documents": []
    }
  ]
}
```

Version 1 accepts exactly `version` and `targets` at the root. Use unique target names
of up to 255 letters, digits, underscores or hyphens without a leading hyphen.
Choose a dotted Blood `namespace`, a `mode`, a nonempty `schema` list and a dedicated
`out` directory. The `documents` list must be empty or absent in `dsl` and nonempty
otherwise. The optional `snapshotMode` defaults to `strict`. Use `compatible` to see
notices for assumptions about missing snapshot fields.

Optional `scalars` maps GraphQL names to either `{"opaque":true}` or a complete set
of `input`, `output`, `encode` and `decode` identifier paths. `allowUncheckedLiterals`
lists scalar names whose literal checks can be skipped. Both policies default to empty.
Optional `limits` accepts nonnegative integers for `sources`, `sourceBytes`, `operations`,
`work`, `issues` and `outputBytes`. Unknown properties and duplicate keys are errors.
The configuration reader allows up to 1 MiB, 65,536 values and 32 nested containers.

## Budgets and diagnostics

All allowances are inclusive per target. Parsing and schema compilation use explicit
limits, as do executable indexing, collection validation and analysis.

| Key | Default | What it bounds |
| --- | ---: | --- |
| `sources` | 1,024 | All named schema and executable files |
| `sourceBytes` | 16,777,216 | Their combined UTF-8 bytes |
| `operations` | 256 | Queries and mutations together |
| `work` | 10,000,000 | Tokens and comments per file, snapshot values, schema definitions, compiler work, spread edges, validation work and field pairs, planning work and retained analysis records |
| `issues` | 100 | Retained errors and warnings across stages |
| `outputBytes` | 33,554,432 | Total bytes of generated Blood sources |

GraphQL parsing and type nesting stop at depth 64. Saved JSON stops at depth 128.
Work applies independently to each stage. During analysis the operations share
one total work allowance. Each starts with the quotient and the first operations
in logical source order each receive one remaining unit. A large operation may
need a higher limit even alongside many cheap operations.

To reproduce a located error, use the first example with `"limits":{"operations":1}`
on `shop`. The second Profile operation exceeds the allowance. Its diagnostic
includes `OPERATION_COUNT` and `operations/profile_with_fragment.graphql` at line 1.
Setting `issues` to zero still returns failure with `truncated` set.

Generation uses strict literal checks by default, including schema defaults, before
any reachability pruning. `generate_with(target, sources, checker)` takes a synchronous
`|str, graphql.Node| -> bool` to verify a custom scalar name and its literal syntax.
Alternatively, set `allowUncheckedLiterals` to a list of permitted scalar names. Each
unchecked use produces a warning and all other unchecked uses are errors. Combining
the two policies is an error. Application JSON codecs never check GraphQL literals.
A strict snapshot can still omit deprecated declarations filtered out by its producer.

## Names and reachability

`operations` starts from variables and selected scalar and enum fields on every
applicable concrete branch. It follows all input members, even an optional enum
missing from the query text. `dsl` covers the application schema, including root
fields and directive arguments. `both` validates the same executable collection
and allocates its names first. Adding an unrelated `PATCH` input cannot rename
an operation's `Patch` type or `encode_patch` function.

Types and variants use PascalCase. Fields and functions use snake_case, so
`userID` and `user_id` both prefer `user_id`. Within each scope, declarations
are ordered by their GraphQL spelling. Reserved names and collisions receive
a suffix derived from the exact coordinate and generated role. Input enums
get an `Input` suffix. The output case `Unknown(str)` is always reserved.
These rules leave GraphQL spelling intact on the wire.

Generated files use UTF-8, LF, a fixed compatibility marker and sorted declarations.
They contain no discovery paths or generation times. For example, a multiline
description containing `$name`, backslashes or `pub fn injected()` becomes a set of
line comments. A literal dollar sign in a Blood string is written as `$$`.

## Consuming the files

Generate into a source directory for the configured namespace. The consumer needs
only `graphql_client`. The [compiled consumer](../../tests/generated/values_tests.blood)
uses the [shared fixture](../../tests/fixtures/codegen/README.md) and imports no
tooling. For example, an operation using `Patch!` gives the following calls.

```blood
let minimal = encode_patch(.{ id: "42" })?
let explicit = encode_patch(.{ id: "42", nickname: .Null, notify: .Value(false) })?
let choice = encode_lookup(.Id("42"))?
let rows = encode_rows(.{ cells: [[.Some(1), .None], []] })?
```

`minimal` contains only the ID. `explicit` also sends a null nickname and a false
flag. Nullable members use `graphql_client.Input<T>`. Non-null members with a
default use `graphql_client.Defaulted<T>`. Both default to `.Omit` so the server
decides the default. List item nulls use `Option`. OneOf choices carry a single
non-null value. Singular edges within a recursive component use `Box<T>`, while
list edges already supply indirection. Encoders limit nested containers to 64.
Unknown output enum strings survive as `.Unknown(text)`.

Configure a custom scalar with entries such as
`"DateTime":{"input":"Instant","output":"DisplayTime","encode":"write_date","decode":"read_date"}`.
Provide `fn write_date(value: Instant) -> Option<std.json.Value>` and
`fn read_date(data: std.json.Value) -> Option<DisplayTime>` in the consumer.
[The fixture codecs](../../tests/generated/app.blood) show both signatures.
The arguments are borrowed. A failed conversion returns `.None`. A null result
from a non-null encoder also fails. The adapter reports `ConversionError` with
the scalar and field or item path. `{"opaque":true}` preserves JSON directly.
The consumer compiler checks symbols and types. Generation never evaluates them.

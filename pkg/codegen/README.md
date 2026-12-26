# GraphQL client generation

`graphql_client_codegen` has no host grants. Embed it with `read_config(text)?` to obtain a
`Vec<Selection>` or construct a `Target` directly. A selection pairs its target with unresolved
schema patterns, document patterns and an output path. Supply the actual buffers to
`generate(target, sources)` for complete operations, selectors or both and `generate_shared(target, sources)`
for shared files in any mode. Names are unique logical labels used for diagnostics, so they
can describe editor buffers that have never been saved.

```blood
let target = graphql_client_codegen.Target { name: "shop", ns: "sample.shop", mode: .Operations }
let sources = graphql_client_codegen.Sources {
    schema: .Sdl([.{ name: "editor.graphqls", text: "type Query { id: ID! }" }]),
    documents: [.{ name: "id.graphql", text: "query ReadId { id }" }]
}
let result = graphql_client_codegen.generate(target, sources)
```

`Sources.schema` also accepts `.Snapshot(.{ name: "api.json", text: snapshot })`.
For `.Operations` and `.Both` set `documents` to a nonempty vector of named buffers.
`.Ok(Generation)` owns ordered `files` with relative paths and UTF-8 text plus `notices`.
`.Err(Report)` owns diagnostics and a truncation flag. Neither result borrows a source.
Only the command resolves paths and writes files. For `.Dsl` omit documents
and pass just the schema. `.Both` emits both APIs in one namespace.
Shared-only callers can migrate from
`generate` and `generate_with` to `generate_shared` and `generate_shared_with`.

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
      "namespace": "sample.shop",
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
A full run emits both APIs for `shop` and standalone selectors for `admin`.
Use `--shared-only` for the shared subset or `--target admin` for that target alone.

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
Parsing and validation have independent limits. Combined generation divides
the planning allowance among file operations, shared types, schema selectors
and named fragments. During analysis the operations share
one total work allowance. Each starts with the quotient and the first operations
in logical source order each receive one remaining unit. Full generation
reserves half of each share for any private edits, revalidation and reanalysis.
A large operation may need a higher limit even alongside many cheap operations.

For full operation output the same division bounds retained syntax, selected
fields, response paths and condition traversal. Repeated fragment references
retain their spreads. A printed standalone document consumes its actual UTF-8
bytes from a target-wide printing allowance of `outputBytes`. The renderer
independently counts all bytes of shared, operation, DSL and fragment files, including headers,
escaping and final newlines, against that same limit. A diagnostic such as
`print Profile`, `conditions Profile` or `render Profile` gives the failing
stage and operation. An exhausted budget returns only a report, even when
`issues` is zero.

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

Combined targets reserve operation-reachable types and codecs, then the
factories, readers and models, then remaining schema declarations and selectors.
The [collision fixture](../../tests/fixtures/combined/schema/query.graphqls)
keeps `shop.ProfileData` for the selected response. The unused input of the
same name receives a suffix. The [unchanged caller](../../tests/combined/control.blood)
must compile in both modes. A DSL caller migrating from `dsl` may see a changed
suffix. Map custom scalars across the entire schema, even when no file uses
them. If a new local codec collides with an operation, qualify its name in
another namespace. Shared-only generation reserves the same operation names.

Types and variants use PascalCase. Fields and functions use snake_case, so
`userID` and `user_id` both prefer `user_id`. Within each scope, declarations
are ordered by their GraphQL spelling. Reserved names and collisions receive
a suffix derived from the exact coordinate and generated role. Long identifiers
are shortened to fit Blood's 128-byte limit including that suffix. Input enums
get an `Input` suffix. The output case `Unknown(str)` is always reserved.
These rules leave GraphQL spelling intact on the wire.

Generated files use UTF-8, LF, a fixed compatibility marker and sorted declarations.
They contain no discovery paths or generation times. For example, a multiline
description containing `$name`, backslashes or `pub fn injected()` becomes a set of
line comments. A literal dollar sign in a Blood string is written as `$$`.

## Consuming the files

Generate into a source directory for the configured namespace. Install
`graphql_client_dsl` for [schema selectors](../dsl/README.md). Compile the
shared files and the entire `dsl/` directory, including the validation schema.
Each API instance loads it once. Host grants and the generator stay outside
the application. Shared-only and named clients need just `graphql_client`.
The [compiled consumer](../../tests/generated/values_tests.blood)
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

## Named operations

With the [Profile inputs](../../tests/fixtures/profile/README.md) and namespace
`sample.shop`, put the following test in `namespace sample`. The test compiles
against `operations/profile.blood` and the shared scalar conversions. The
factory prepares a request without transport access. `execute` and
`decode_response` both infer `shop.ProfileData` from the operation.

```blood
test "operation consumer example Profile" {
    let op = shop.profile(.{ id: "42", first: 3 })?
    let raw = graphql_client.RawReply.json("{\"data\":{\"user\":{\"name\":\"Ada\",\"label\":null,\"posts\":[{\"title\":\"hello\"}]}}}")
    provide { graphql_client.Recording([.Ok(move raw)]) } {
        let reply = graphql_client.execute(op)?
        let data = graphql_client.require_data(reply)?
        assert data.user is .Some(u) && u.name == "Ada" && u.label.is_none() && u.posts[0].title == "hello"
    }
}
```

The alias `label` is the public field. An omitted alias, a null post and a
malformed title produce different path-aware errors. The companion operation
`shop.profile_with_fragment` has its own model and prints both spreads and a
single fragment definition. Its `first` binding remains required even though
only the fragment uses it.

### Mutations and options

Generate the [Health and UpdateUser inputs](../../tests/fixtures/operations/README.md)
with namespace `sample.shop`. `shop.health()?` sends an empty variables object.
`shop.update_user(.{ patch: .{ id: "42" } })?` sends just the patch ID. The
server applies the defaults for `note` and `notify`. Use `.Null` to clear a
nullable input and `.Value` to supply a value, including false or an empty
string. Both `Input` and `Defaulted` start at `.Omit`. The latter cannot be null.

```blood
test "operation consumer example UpdateUser" {
    let op = shop.update_user(.{
        patch: .{ id: "42", nickname: .Null },
        note: .Value(""), notify: .Value(false)
    })?
    let raw = graphql_client.RawReply.json("{\"data\":{\"updateUser\":{\"id\":\"42\",\"nickname\":null}}}")
    provide { graphql_client.Recording([.Ok(move raw)]) } {
        let reply = graphql_client.execute(op)?
        let data: view shop.UpdateUserData = graphql_client.require_data(reply)?
        assert data.update_user.id == "42" && data.update_user.nickname.is_none()
        assert graphql_client.RecordingLog.request_count() == 1
    }
}
```

`shop.update_user_with_options(value, limits, .Some(move extensions))` accepts
a `graphql_client.Limits` and an optional JSON object. Use `.None` to omit
extensions. Variable-free operations take only these two arguments in their
options companion. The runtime checks the final escaped request size and
sends once per execution. An input conversion failure carries a scalar and
a path such as `variables.patch.at`. A transport timeout is returned directly.

### Conditional selections and partial data

Add this operation to the Profile schema. A directive controls presence, and
schema nullability controls the value inside `.Present`.

```graphql
query Conditional($show: Boolean! = false) {
  user(id: 1) { name label: nickname @include(if: $show) }
}
```

```blood
test "operation consumer example Conditional" {
    let absent = "{\"data\":{\"user\":{\"name\":\"Ada\"}}}"
    let active = "{\"data\":{\"user\":{\"name\":\"Ada\",\"label\":null}}}"
    let partial = "{\"data\":{\"user\":{\"name\":\"Ada\",\"label\":null}},\"errors\":[{\"message\":\"hidden\"}]}"
    for (show,body) in [(false,absent),(true,active),(true,partial.clone())] {
        let op = shop.conditional(.{ show: .Value(show) })?
        let raw = graphql_client.RawReply.json(body)
        let decoded = graphql_client.decode_response(op,raw)?
        provide { graphql_client.Recording([.Ok(move raw)]) } {
            let reply = graphql_client.execute(op)?
            for result in [move reply,move decoded] {
                let strict = try graphql_client.require_data(result)
                if body == partial { assert strict is .Err(.Policy) && result.errors.len() == 1 }
                else { assert strict.is_ok() && result.errors.is_empty() }
                let .Value(data) = result.data else { assert false; return }
                let .Some(u) = data.user else { assert false; return }
                assert u.name == "Ada"
                if show { assert u.label is .Present(.None) } else { assert u.label is .Skipped }
            }
        }
    }
}
```

Use `reply.data` and `reply.errors` together to keep usable siblings. For strict
access, `require_data` rejects a partial response. A missing active key instead
produces a model failure that retains the server's errors, extensions and allowed
response metadata. The default diagnostic gives the operation, path and type
without including response values or server messages.

### Abstract results

For a union or interface, select `kind: __typename` directly to expose the
tag. In the [Animals operation](../../tests/fixtures/abstract/operations/animals.graphql),
`sound` comes from a different field for each pet. The type case determines
the meaning of the field and the wrappers of the result.

```blood
test "operation consumer example Animals" {
    let op = shop.animals()?
    let body = "{\"data\":{\"pets\":[{\"kind\":\"Dog\",\"sound\":\"woof\"}],\"nodes\":[],\"future\":null}}"
    let reply = graphql_client.decode_response(op,graphql_client.RawReply.json(body))?
    let data = graphql_client.require_data(reply)?
    assert data.pets[0] is .Dog(dog) && dog.kind == "Dog" && dog.sound == "woof"
}
```

An unknown object decodes into `.Unknown { type_name, common }`. The common
record uses the abstract declaration's types and selections available to a
future object. Fields selected only by matching today's concrete branches
stay in their respective cases.

The optional target setting `"discriminator":"auto"` is the default. Where
there is no reliable tag, it adds a private alias of `__typename` to that
operation, validates it again and prints the edited document. This can change
the document digest. A tag under a condition or only on currently known
objects cannot identify every future object. Choose `"discriminator":"preserve"`
to require an authored selection and receive a located error if one is missing.
Both policies use the same versioned printer.

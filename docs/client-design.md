# Client design and acceptance tests

[Runtime guide](../pkg/runtime/README.md) · [Executable reference](../tests/fixtures/profile/README.md) · [Shared GraphQL APIs](graphql-changes.md)

The generator and the DSL share GraphQL rules and a wire contract. Their result types are constructed at different times. The file generator knows every response key when it writes Blood. The DSL knows the types of its selected expressions when Blood compiles the consumer, while aliases, values and some query choices are known only when the program runs.

## 1. One execution path

```text
SDL or saved JSON --> schema index
                     |
                     +--> check operations --> emit typed factories --+
                     |                                                |
                     +--> emit DSL scopes --> build and validate ------+
                                                                      |
                         Operation<T, R> <----------------------------+
                            |        |
                         request   reader
                            |        |
                  transport reply -->+--> Response<T>
```

The [offline generator](../pkg/codegen/README.md) emits named operations or schema selectors. Both return the same `Operation<T,R>` and accept an application transport. Section 5 describes planned deployment features. These excerpts abbreviate the [public operation](../pkg/runtime/operation.blood), [value types](../pkg/runtime/values.blood) and [transport](../pkg/runtime/transport.blood).

```blood
pub trait Reader<T> {
    fn read(reader: Self, data: std.json.Value) -> T fails { DecodeError }
    fn expected(reader: Self) -> str { "Object!" }
}

pub struct Operation<T,R> { priv request: Request, priv reader: R }
pub enum Payload<T> { Absent, Null, Value(T) }
pub struct Response<T> {
    data: Payload<T>,
    errors: Vec<GraphQLError>,
    extensions: Option<std.json.Value>,
    meta: ResponseMeta
}

pub service Transport {
    fn send(request: Request) -> RawReply fails { TransportError }
}
```

- `operation(move request, move reader)` combines the checked request and reader. `execute(op)` requires `Transport` and returns `Response<T>` or a local failure. [Standalone encoding](../examples/encoder.blood.example) and `decode_response(op, reply)` work without a transport. `require_data(response)` borrows an error-free value under an opt-in strict policy.
- `Request` owns the operation kind, name, finalized document, variable object, optional extensions, limits and prepared UTF-8 envelope. Use `op.request().body()` for the bytes as a string. The [adapter](../examples/adapter.blood.example) owns the endpoint and credentials. `RawReply` carries response bytes and optional status, media type and correlation identifier.
- A typed reader owns its keys, codecs and any resolved inclusion conditions. Walk borrowed JSON values and return owned results. Do not retain views into a discarded response, copy whole subtrees for each field or serialize data again just to decode it.
- M2 accepts named queries and mutations. Persisted IDs, subscription delivery and an unvalidated raw API are outside the current execution contract.

### First integration fixture

The [named factory](../examples/named.blood.example) uses the runtime alone. The [generated projection](../examples/projection.blood.example) pairs each selection with an owned reader and uses the pinned GraphQL library to validate and print detached syntax. The [test host](../tests/runtime/host_tests.blood) stages these producers separately, without schema files, operation files or expected request data. Each recorded request must match this JSON with exact decoded `query` bytes and typed bindings.

```json
{
  "operationName": "Profile",
  "query": "query Profile($id: ID!, $first: Int!) { user(id: $id) { name label: nickname posts(first: $first) { title } } }",
  "variables": { "id": "42", "first": 3 }
}
```

The decoded document is 111 UTF-8 bytes with no trailing newline. The current `graphql_server.digest` returned `aec18ba82ca5ba9abe070f470ce3c037f9efe1527a3b253a7e9346831cb1e9f6`. Changing only the ID or page size must preserve that hash. Changing the alias should change it.

```json
{"data":{"user":{"name":"Ada","label":null,"posts":[{"title":"hello"}]}}}
```

The named reader returns a `ProfileData` containing a present `ProfileUser` with a null label and one post. The projection returns `.Some(("Ada", .None, ["hello"]))`. Both consumers check a null user, missing alias, partial field error, malformed replies and changed variables. The [projection tests](../tests/runtime/projection/cases.blood) also change the alias, release the builder and decode twice without rerunning either callback. The verifier sends each recorded reference request to an isolated server and feeds its actual reply to the corresponding reader.

### Errors and presence

Follow the [GraphQL response format](https://spec.graphql.org/September2026/#sec-Response-Format). Network, cancellation, limits, HTTP failures without a trustworthy GraphQL body, malformed envelopes and model decoding failures are distinct local failures. A valid GraphQL error belongs in the response.

| Received envelope | Meaning | Result |
| --- | --- | --- |
| `{"errors":[{"message":"Invalid ID"}]}` | Request failed before execution | `.Absent` and the error |
| `{"data":null,"errors":[{"message":"Root failed"}]}` | Null propagated to the root | `.Null` and the error |
| `{"data":{"user":null}}` | Successful lookup with no matching user | Static `.Value(data)` with `data.user == .None`, DSL `.Value(.None)` |
| Object data plus field errors | Partial execution | Decode data and keep every error |
| No data or errors, invalid JSON, wrong field type, missing required response key | Invalid protocol or unexpected shape | Typed failure with location and retained safe metadata |

Preserve error messages, one-based locations, response paths with string keys and numeric list indexes, arbitrary JSON extensions and top-level extensions. Decode errors identify the operation, alias-aware path, expected type and actual JSON kind. Keep server errors available if model decoding also fails. Never log response bodies or variable values by default.

## 2. Generation pipeline

1. **Load.** Validate config version, keys, namespace, modes, output ownership and scalar mappings before writing. Resolve globs relative to the config. Deduplicate inputs, reject overlaps, sort normalized logical paths and exclude outputs. Treat empty required sets and unexpected document kinds as diagnostics. Resolve paths safely under their declared roots. Keep credentials and absolute machine paths out of generated files.
2. **Compile and validate.** Use `graphql.load_sources` and `graphql.schema.compile` for SDL, or `graphql.introspection.load` for one saved JSON response. Surface import notices and JSON paths. A snapshot can omit deprecated members even in strict mode. For `dsl`, traverse `schema.view().types()`, directives and declared roots directly. For file operations, load the named documents separately, call `graphql.index_documents` and validate the entire index once with `graphql.validate.document`. Require unique operation names for generated APIs.
3. **Plan results.** Enumerate headers with `graphql.analyze.operation_at`. Call `graphql.analyze.operation` for each named operation. Read `variables()`, `dependencies()` and `result()` while the schema, source index, validated document and plan are live. Map the merged fields of each concrete branch into owned generator records. Keep response keys, type wrappers, presence conditions, origins and codecs separate. Use the dependency records to index fragment and schema-coordinate use. Follow reachable input definitions recursively with a visited set, including optional members absent from the query text.
4. **Discriminate and print.** For abstract results with an unknown-type fallback, reuse a discriminator with `Unrestricted` coverage. `KnownTypes` only covers today's implementors. Where needed, insert a collision-free aliased `__typename` into the appropriate selection set, never at a subscription root. Hide synthetic fields from the public result. In preserve-document mode, diagnose missing coverage. After edits, validate and analyze the final document again. Use `graphql.print.operation` on that same syntax to preserve selection order and include exactly the reachable fragments. Record `graphql.print.format_version()` with the generated artifact.
5. **Emit Blood.** Generate shared reachable inputs and codecs once, then operation-specific models and readers or schema selectors. Honor field aliases exactly on the wire. Deterministically map GraphQL identifiers to Blood names. Handle `type`, `match`, helper names, filenames differing only in case, acronyms and names that collapse to the same spelling. Use a stable coordinate-based suffix. Preserve existing wire names in the encoder and decoder.
6. **Escape and commit.** Use separate encoders for GraphQL source, JSON and Blood string literals. In Blood source escape `$` as `$$`. Quote documentation as comments line by line, and treat config type and function paths as identifiers, never raw code snippets. Emit sorted files with LF, a generator compatibility version and no timestamps. Stage complete outputs, verify ownership, then replace changed files with rollback on failure. Delete only unchanged previously generated files tracked in the target inventory. Protect manually edited files and symlink escapes. A second generation should write nothing.

The pure `generate(target, sources)` interface returns a file set or diagnostics. Each pass bounds aggregate input, operations, work, issues and generated bytes. A failed operation invalidates the entire target. Full generation supports `operations`, `dsl` and `both`. A combined target adds `operations/` and an optional `fragments/` beside `dsl/`, with shared codecs and types in one namespace. The [Profile selectors](../examples/selectors.json) generate this tree.

```text
generated/catalog/
  scalars.blood
  dsl/api.blood
  dsl/arguments.blood
  dsl/post.blood
  dsl/query.blood
  dsl/schema.blood
  dsl/selections.blood
  dsl/user.blood
  dsl/variables.blood
  .blood-gql-files.json             # ownership and content hashes
```

Operations follow reachable selections. DSL output follows the schema's declarations. The [recursive measurements](dsl-measurements.md) exercise different traversal depths with one generated scope per composite type.

## 3. Mapping GraphQL to Blood

| GraphQL case | Blood representation | Required behavior |
| --- | --- | --- |
| `String!`, `ID!`, `Boolean!`, `Int!`, `Float!` | `str`, `str`, `bool`, `i32`, `f64` | Preserve IDs as strings, check signed 32-bit bounds and reject non-finite floats. |
| `[String]` | `Option<Vec<Option<str>>>` | Both the list and each item may be null. |
| `[String!]`, `[String]!`, `[String!]!` | `Option<Vec<str>>`, `Vec<Option<str>>`, `Vec<str>` | Apply wrappers recursively, including nested lists. |
| Required input, no default | `T`, no constructor default | Blood reports missing arguments. |
| Non-null input with a default | `Defaulted<T>` with `Omit` or `Value(T)` | Omission lets the server apply its default. Explicit null is impossible. |
| Nullable input with or without a default | `Input<T>` with `Omit`, `Null`, `Value(T)` | Omission removes the key. Null writes JSON null. Neither means an empty string. |
| Conditional output | `Presence<T>` with `Skipped` or `Present(T)` | A skipped nullable field differs from `Present(.None)`. |
| OneOf input | Enum with one non-null payload per member | Encode exactly one key. |
| Recursive input | Use `Box<T>` on necessary singular recursive edges. `Vec<T>` already adds indirection. | Reject invalid infinite required cycles at schema time. |
| Enums | Closed input enum and output enum with `Unknown(str)` | Unknown received values round-trip for display. They cannot be supplied as known inputs. |
| Interface or union | Operation-specific tagged cases plus an unknown concrete-type case | Keep selected common fields when possible and discriminate using the actual type name. |

Apply input presence to variables, arguments and input-object members. List elements may be nullable but they cannot be omitted. For a variable default, leave the key out and keep the default in the document. Resolve its effective value locally only where needed for decoding inclusion conditions.

For a mutation accepting `input Patch { id: ID! nickname: String notify: Boolean! = true }`, generate these distinct encodings. The server decides the business meaning of a null nickname.

| Blood input | JSON value for `patch` |
| --- | --- |
| `.{ id: "42" }` | `{"id":"42"}` |
| `.{ id: "42", nickname: .Null }` | `{"id":"42","nickname":null}` |
| `.{ id: "42", nickname: .Value(""), notify: .Value(false) }` | `{"id":"42","nickname":"","notify":false}` |
| `.{ id: "42", notify: .Null }` | Compile error. `Defaulted<bool>` has no `Null` variant. |

- **Scalar codecs.** A mapping names Blood types and JSON encoder and decoder symbols. Allow different input and output types. Emit references for the consumer's compiler to check. Diagnose an unmapped used scalar in strict mode. Offer explicit opaque JSON per scalar for exploratory use. An operations-only build should ignore unmapped unused types.
- **Literal checking.** A JSON codec alone cannot validate a custom scalar literal in a document or schema default. Prefer variables. The CLI never loads application code. Reject unchecked literals by default. For explicit opaque handling, inspect every reported unchecked literal and enforce the target's scalar allowlist. In-process callers can supply a synchronous checker through `compile_with`, `load_with` and `document_with`.
- **Presence.** Read `field.presence()` separately from `field.type_ref().nullable()`. Evaluate the analyzer's symbolic conditions with actual variables and defaults. If a key should be present, a missing key is a decode error even when its value is nullable. Let the server perform null propagation. Stop reading children beneath a valid null parent.
- **Unknown behavior.** Generate typed arguments and locations for declared directives. If a directive changes the response protocol, require an explicit implementation. Reject unsupported `@defer` and `@stream` at generation or finalization with an actionable diagnostic.

## 4. A schema-wide DSL with typed results

Use a generic `Pick<P,T,R>`. `P` is the parent schema scope, `T` is the exact projected value, and `R` is a concrete reader implementing `Reader<T>`. Store a selection tree, typed argument bindings and the reader. Construct these through checked primitives. The [Blood ownership guide](https://github.com/anomalyco/blood/blob/v0.0.20/docs/guide/ownership.md) limits closures to call sites. Run each selection callback once to build its value, then discard the callback. Never rerun application code to decode a reply.

| Expression from `Profile` | Output type | Reader action |
| --- | --- | --- |
| `u.name()` | `str` | Read the non-null `name` string. |
| `u.nickname("label")` | `Option<str>` | Read `label`, accepting a JSON null. |
| `u.posts(.{ first: 3 }) { p => p.title() }` | `Vec<str>` | Iterate `posts` and apply the title reader. |
| `catalog.select3(...)` | `(str, Option<str>, Vec<str>)` | All children must have the same parent scope. Read in constructor order. |
| `q.user(...) { ... }` | `Option<(str, Option<str>, Vec<str>)>` | Apply the three readers only if `user` is non-null. |

### Generated API

- Emit one selector scope per object, interface or union, plus typed case selectors for abstract types. A scalar method takes its declared arguments and optional alias. A composite method additionally requires a correctly scoped child selection. Required arguments have no default. Optional members default to omission. Generate query and mutation entry points only for mapped roots, including custom root names.
- Offer `select2` through `select6` for flat tuples and `.and(other)` for arbitrary composition. Generate the small helpers once per target. A single pick needs no grouping. For large stable shapes, export the document to get named records. Measure generic specialization cost before increasing arities.
- Generate `on_user` and `on_team` for a `SearchResult = User | Team` union. Each case takes a typed child selection and returns `Branch<T>` with `Matched(T)` or `Other(typename)`. The containing selector reuses an unconditional discriminator or inserts a hidden, collision-free alias. Common interface fields can be grouped with cases.
- `.include_if(flag)` and `.skip_if(flag)` produce `Presence<T>`. An application can also choose between same-typed picks in Blood. For choices with different return types, branch around execution or project a tagged case. Keep the two branch types explicit.
- A mutation uses `api.mutation`. Preserve selection order even when aliases sort differently. The later streaming milestone adds `api.subscription` with a single legal root and reuses variable models, readers, errors and cancellation semantics.

### Finalization

1. Build `catalog.Api.new()?` once. The embedded validation SDL contains application declarations, defaults, effective OneOf markers and directive definitions. The payload also records the identity of each approved custom literal. These details ship in the binary. Input paths, source comments and snapshot metadata are excluded. Each instance compiles one in-memory schema and reuses it across operations.
2. Walk the finished tree in selection order, visiting a field's arguments before its children. Assign automatic variable names by argument name, then stable numeric suffixes. Reserve explicit names first. Order declarations by first occurrence. Reuse an explicit variable handle only when types, defaults and bindings agree. Do not deduplicate by equal runtime values. Omitted arguments create neither a variable declaration nor a wire argument.
3. Put application values in the JSON variable object, including directive arguments. Only validated GraphQL names can enter aliases, operation names or explicit variable names. Construct a `graphql.Node` document containing selections, variable definitions, discriminators and any named fragments. Pass `.Detached(root)` to `graphql.validate.document`. Analyze the validated document for final shape and dependency checks and print the same root once with `graphql.print.operation`. Return an owned `Operation<T,R>` that can outlive the tree.
4. Borrow the final text with `op.request().document()` and the coordinates and variable definitions with `graphql_client_dsl.inspect(op.reader())`. The text includes explicit constant defaults. Bound values, extensions and credentials stay separate. A failed build provides no operation to export or send. See the [examples and limits](../pkg/dsl/README.md#inspection-and-limits).

Blood catches unknown fields, wrong parent scope, bad argument types and missing child selections. Finalization catches dynamic name errors, conflicting aliases or variable bindings, impossible branches and resource limits. A server may still reject a structurally valid operation for application-specific reasons. Report the failing stage accurately.

### Promote a DSL selection to a file operation

Build the selection once with the desired operation name, aliases and directives.
Copy the finalized document in a local tool or test harness with filesystem
access. For example, call `save_document("input.graphql",op.request())?` with
a fresh destination. The application libraries require no filesystem grants.

```blood
fn save_document(path: str, request: graphql_client.Request) needs { std.sys.Fs } fails { std.sys.IoError } {
    std.sys.write_text(path,request.document())?
}
```

Keep the variables, transport credentials and request extensions separate.
Check the document for intentional public constants, including variable
defaults, before committing it. A named spread already includes every required
definition once. Never append the originals to this input.

1. Copy the schema or saved snapshot into an empty generation project. Use
   the same scalar policy and an `operations` target whose only document is
   `input.graphql`. Use an independent namespace during the comparison.
2. With the offline command on your path, run the following in that project.

```sh
blood-gql generate --config graphql-client.json
blood-gql check --config graphql-client.json
```

3. Compile the generated sources with `graphql_client` and your application
   codecs. Bind the same variables, limits and extensions through the new
   factory. For `Profile` use `profile(.{ id: "42", first: 3 })?`. Compare
   the document bytes, variable values, operation kind and name. Execute
   against a recorded response and check each selected field.
4. Save the reviewed document under version control. Replace the old call
   once the checks agree. A generated discriminator in the capture is now
   an authored field and may also appear on the regenerated record.

Run `python3 -B tests/replay.py` from this repository for a complete rehearsal.
It includes alias and private-value controls, fragments, defaults, a mapped
scalar, conditional writes and replies with partial data.

## 5. Transport and deployment

### HTTP

Use [Blood's HTTP client service](https://github.com/anomalyco/blood/blob/v0.0.20/pkg/http/README.md) behind an optional layer requiring `http.Client`. Test with `http.Client.Stub` and a real loopback server. A caller may provide its own `Transport` for an existing production networking stack. The Blood 0.0.20 HTTP package warns against production use of its pre-alpha TLS and cryptography. Document that constraint before promoting the native network adapter.

- Follow the [GraphQL over HTTP draft](https://http-spec.graphql.org/draft/). Default to JSON POST with `query`, `operationName`, `variables` and optional `extensions`. Send `Accept: application/graphql-response+json, application/json;q=0.9`. Allow explicit query-only GET with an encoded length limit, no sensitive variables by default and the local server's configured preflight header. Never use GET for mutations.
- Check media type and status together. Read `application/graphql-response+json` even on 400 or 422. Accept legacy `application/json` on successful HTTP responses. Treat other error bodies as transport failures by default. Keep status and correlation IDs. Bound response size, JSON depth, collection sizes and reported errors.
- Supply authentication and correlation headers per call through application layers. Do not forward credentials across origins or follow redirects implicitly. Enforce an overall deadline including retries and respect cancellation. Default to one attempt. Retry transient query failures only under explicit policy. A timeout after sending a mutation has an unknown outcome.
- Collect operation kind, stable ID, duration, attempt count and status. Exclude raw documents, variable values and secrets. Keep caches and batching optional. The local adapter rejects JSON arrays, so a client cannot assume batch support.

### Persisted operations and schema changes

Store a manifest format version, printer version and a sorted entry per operation with name, kind, exact UTF-8 document, SHA-256 ID and used coordinates. Keep the schema revision separate from the operation ID. The local `graphql_server.digest` must equal the ID for exactly the bytes sent. A different ordering or an injected `__typename` can change the hash even when results look equivalent.

| Policy | First request | Follow-up |
| --- | --- | --- |
| Plain default | Full document | No persisted negotiation |
| [Automatic persisted queries](https://www.apollographql.com/docs/apollo-server/performance/apq) | `extensions.persistedQuery` with `version: 1` and `sha256Hash` | On a trusted, explicit pre-execution `PERSISTED_QUERY_NOT_FOUND` with no data, resend once with the matching text, hash and variables. For `PERSISTED_QUERY_NOT_SUPPORTED`, allow one plain query only if the caller enables fallback. |
| Registered only | Approved ID with variables | No automatic registration or text fallback. Reject an unregistered dynamic shape locally. |

Start automatic negotiation with queries. Keep mutations on the full-document or pre-registered path by default. Never interpret a field error, timeout or dropped connection as a cache miss. During deployment, preload old and new IDs with `graphql_server.register`, verify the registry can hold them, deploy clients and retire old entries after old consumers drain. Keep the previous manifest for rollback.

For `diff`, revalidate known operations against both schemas. Compare projected wrapper types, enum membership, concrete branches, required inputs, scalar mappings and defaults even when the document still validates. Report separate categories for invalid operation, changed generated signature, behavior change, deprecation and schema-only change. Show the operation and declaration sites. A removed field unused by file-based operations can still break a DSL consumer, so regenerate the DSL and type-check downstream code in CI.

### Streaming

Use a separate event service with an owned handle, `next` and `cancel`. Deliver one `Response<T>` per event. Preserve partial errors on an event without terminating a healthy stream. Model terminal protocol failure, completion and cancellation separately.

1. Implement [GraphQL over SSE](https://github.com/enisdenjo/graphql-sse/blob/master/PROTOCOL.md#distinct-connections-mode) in distinct-connection mode. Decode split UTF-8, multiline data, heartbeats, `next` and `complete`. Release the live response body exactly once.
2. Add [graphql-transport-ws](https://github.com/enisdenjo/graphql-ws/blob/master/PROTOCOL.md). Check negotiation and acknowledgement deadlines, scoped unique IDs, ping/pong, interleaved results, operation errors, completion races and disconnect cleanup.
3. Cap per-stream buffered bytes and active operations. Make reconnection explicit. Resubscription may duplicate or miss events unless the application supplies a cursor and replay contract. Test against a live host embedding the server primitives and an independent implementation. In-memory frame tests alone are insufficient.

## 6. Verification matrix

| Fixture | Required assertions |
| --- | --- |
| `Profile` in three modes | Same final query bytes, variable object and decoded values. A quote-containing ID never enters the document. An alias maps to the correct JSON key. |
| Fragment in another file | Reachable shared fragment included once per operation. Duplicate definition points at both files. Cycles, unknown fields and an invalid second operation fail generation. |
| Nested lists, defaults and OneOf | Round-trip every wrapper, omitted versus null versus supplied, explicit null default, input cycles, out-of-range numbers and custom codecs. |
| Conditional interface and union | Merge repeated fields, omit legitimately skipped fields, preserve nulls and unknown cases, reject impossible selections and missing discriminators. |
| Negative consumers | Unknown field, wrong parent, missing or wrong argument, invalid enum, absent child, child on a scalar and access to an unselected static field all fail for the intended diagnostic. |
| Runtime failures | Preserve partial data, extension objects, alias and index paths. Malformed JSON, wrong shape and over-limit results fail without a trap. A failed builder never calls the transport. |
| Real server | Isolated direct execution and HTTP loopback agree. Verify request errors, offline stubs, mutation order and no duplicate mutation after an uncertain failure. |
| Persisted operations follow-up | Reject stale manifests, verify stored IDs and exercise registered requests, explicit misses and hits. |
| Generator lifecycle | Reordered inputs, CRLF and repeated builds give stable output. Stale check writes nothing. Broken input preserves previous output. Deleted operations do not remove user files. |
| Scale and packaging | Test tiny, recursive and large schemas, repeated fragments and deeply nested readers. Record emitted sizes, compile cost, peak memory and decode latency. Verify frozen Git installs without a warm project cache and confirm the runtime needs no host grants. |

Keep a small handwritten reference corpus checked into the test suite. Use the existing pinned GraphQL.js version to refresh expected outcomes separately. Normal generation, checking and tests should work offline with Blood and locked dependencies.

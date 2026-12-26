# Shared GraphQL library changes and server compatibility

[Current dependency and APIs](../PLAN.md#graphql-dependency-readiness) · [Client milestones](../PLAN.md#implementation-sequence) · [Server differences](#regression-cases)

**Delivered in [graphql.blood at `f5f2c9b`](https://github.com/cjanietz/graphql.blood/blob/f5f2c9b95fd5315c3f3ade92e078b600c3786c38/docs/api.md).** The client can use the public source, printer, schema, validation, analysis and saved introspection APIs today. Sections 1–4 preserve the original design rationale and sketches. Use the linked public API for signatures. Server adoption is independent of the client release.

## Starting point

The original comparison used [graphql.blood at 95299a0](https://github.com/cjanietz/graphql.blood/tree/95299a033f2f51950d8b1d82413a66bfbc24420e) and [graphql-server.blood at b80c201](https://github.com/cjanietz/graphql-server.blood/tree/b80c201eda2c75e2100c08a3eb8c5e5684352728). The server at that revision pins this parser. The proposed division of responsibility follows.

| Existing implementation | Reuse or extract into `graphql.blood` | Keep in `graphql-server.blood` |
| --- | --- | --- |
| [Tree, Node, Kind and Role](https://github.com/cjanietz/graphql.blood/blob/95299a033f2f51950d8b1d82413a66bfbc24420e/ast.blood) | Preserve node representation, spelling, half-open byte spans and public parsers. Add borrowed accessors and explicit source ownership. | Forward existing accessors for consumers. |
| [Schema helpers and compiler](https://github.com/cjanietz/graphql-server.blood/blob/b80c201eda2c75e2100c08a3eb8c5e5684352728/schema.blood#L18) | Name and member lookup, schema linking, extension checks, wrappers, interfaces, possible types and schema diagnostics. | Resolver binding table, server configuration and public `Schema` façade. |
| [Executable validation](https://github.com/cjanietz/graphql-server.blood/blob/b80c201eda2c75e2100c08a3eb8c5e5684352728/validation.blood#L92) | Standard rules, fragment graph, variable usage, response-key merging and result analysis. | `Prepared`, policy identity, operation selection interface and custom server rules. |
| [Inputs](https://github.com/cjanietz/graphql-server.blood/blob/b80c201eda2c75e2100c08a3eb8c5e5684352728/inputs.blood#L21) and [scalars](https://github.com/cjanietz/graphql-server.blood/blob/b80c201eda2c75e2100c08a3eb8c5e5684352728/scalar.blood#L6) | Requiredness, compatible variable positions, built-in literal validation, constant defaults and input-object validation. | Live variable coercion, application scalar conversion, resolver argument maps and output completion. |
| [Introspection](https://github.com/cjanietz/graphql-server.blood/blob/b80c201eda2c75e2100c08a3eb8c5e5684352728/introspection.blood#L20) | Built-in directives, meta-field definitions, allowed lookup locations and type metadata. | Executing introspection and enforcing the server's introspection policy. |
| [Operation registration](https://github.com/cjanietz/graphql-server.blood/blob/b80c201eda2c75e2100c08a3eb8c5e5684352728/extensions.blood#L37) | Provide stable executable printing. | Verify the submitted bytes, maintain the registry, enforce access, capacity and server policy. |

Keep HTTP, JSON request envelopes, generated Blood naming, code templates, file discovery, CLI flags and credentials out of `graphql`. The compiler should never need to instantiate a server. Measure parser-only compile cost after the additions. If it becomes substantial, the namespace boundary makes a later package split possible.

## 1. Tree and source API

Add small functions, with names below serving as API sketches.

- `graphql.ast.child(node, role)` and `member(node, role, name)` return optional borrowed nodes. Add `name`, `response_key`, `named_type` and `type_text`. Give callers a way to iterate matching children in source order without allocating a vector of cloned nodes. Distinguish an absent child from an empty string.
- Represent types as a reference to a named type plus an ordered sequence of list and non-null wrappers. Expose nullability, list element, leaf type, input/output kind and requiredness. Retain the difference between no default and a `NullValue` default.
- Parse each named file once with `parse_with`, `locations: true` and its actual logical path. Own the resulting trees in a source set. Retain `SourceId` plus `Span` for each definition, field, variable usage and extension member. A side table keyed by stable node or definition paths avoids breaking `Node` construction. Synthetic selections and meta definitions get explicit origins.
- A diagnostic has a stable rule code, severity, primary origin, related origins, message and optional schema coordinate. Render a source excerpt on demand. Retain zero-based UTF-8 byte ranges and the parser's one-based scalar positions. Test CRLF, emoji before an error, a duplicate across two files and a member from an extension. Never slice a span against an unrelated file.
- Return the first syntax error for each bad input as today. Collect independent semantic errors up to a caller-supplied budget. Sort reports by logical source path, offset and rule. Suppress cascades rooted in unresolved names. The server can request one error.

## 2. Schema index

`graphql.schema.compile(sources, options)` should own the compiled schema. A borrowed `SchemaView` exposes read-only lookups to validators, generation and server adapters. Intern identifiers per compilation. Persist names or coordinates across builds, never numeric IDs.

1. Index type definitions, directive definitions and the schema declaration in their own name spaces. Reject executable definitions in schema input. Pass two applies extensions to their original kinds even when the extension file sorts first. Preserve their origins, detect duplicates across files and handle explicit and conventional root operation types.
2. Install built-in scalars, directives and introspection metadata under GraphQL's reserved-name rules. Resolve references to fields, arguments and input values. Expose documentation, defaults, deprecated members and reasons, scalar `specifiedByURL`, directive locations and repeatability.
3. Validate input and output positions, nonempty type members where required, root object types, interface implementation and covariance, union members and transitive possible types. Detect required singular input cycles, default-value cycles and invalid OneOf definitions. Legal recursive inputs survive as references.
4. Expose `root(kind)`, `type(name)`, `field(parent, name)`, `argument`, `input_field`, `directive`, `possible_types`, `overlaps`, `is_subtype` and a stable iterator over public types. Support `__typename` on composite values and `__type` and `__schema` at the query root. Keep internal synthetic objects out of the application type list.
5. For introspection snapshots, build the same logical index from `data.__schema` or a bare `__schema` object. Walk `ofType` to the named type, parse default strings with `parse_const_value` and reject truncated wrappers. Record unavailable features, including missing applied directives. Compare equivalent SDL and JSON on the information they actually share. Network fetching belongs to a separate tool.

The first version can store normalized definitions as `graphql.Node` values and maintain compact lookup tables. Avoid serializing SDL, concatenating files to recover locations or copying whole subtrees on each lookup.

## 3. Executable validation and selection analysis

Offer two entry points over the same implementation. `validate` checks a complete document set. `analyze` additionally returns an operation plan with resolved definitions and response shape. Support both parser trees and well-formed constructed executable nodes so the DSL can validate without printing and reparsing on every call.

- **Document graph.** Index operations and fragments across files. Check uniqueness, known and used fragments, cycles, legal type conditions, possible spreads, root availability and the lone anonymous operation rule. Named operations are an additional generator policy. Check variable definitions and transitive usages per operation, including usages in fragments and directives.
- **Selections.** Check field existence, required sub-selections, leaf restrictions, argument names, duplicate input keys, required values, defaults, list coercion, enums, built-in scalar ranges and directive locations, repetition and arguments. Validate standard directives before evaluating them. The generator should warn on deprecated coordinates with both use and declaration locations.
- **OneOf.** Require nullable fields without defaults and exactly one supplied non-null member. Check an input variable used as a OneOf member as a non-null position, including the specification's default rules. Keep the final runtime check after coercion. See [OneOf input objects](https://spec.graphql.org/September2026/#sec-OneOf-Input-Objects) and [variable positions](https://spec.graphql.org/September2026/#sec-All-Variable-Usages-Are-Allowed).
- **Subscriptions.** Collect one root response key through fragments. Check the underlying field for introspection even when aliased. Reject root `@skip` and `@include`, including through spreads. These restrictions apply at the [subscription root](https://spec.graphql.org/September2026/#sec-Single-Root-Field), while nested selections may be conditional.
- **Custom scalars.** Separate the GraphQL type check from an application's conversion policy. Offer a caller-provided literal checker or an explicit opaque policy for tooling. The latter validates placement and records that value semantics remain unverified. Preserve strict server conversion unless a converter is configured. A client codec alone cannot make the server accept a scalar.
- **Budgets.** Bound source bytes, tokens, comments, nesting, total graph visits, fragment expansion, field-pair comparisons, diagnostics and output size. Respect the parser's current depth ceiling of 64. Use iterative graph walks or explicit bounds across files. Memoize fragments by context and do not materialize exponentially repeated spreads.

### Field merging is a prerequisite

The server validator at `b80c201` stores one field signature per response key and creates a fresh nested map for each field occurrence. It cannot see conflicts between two child selections on the same parent. A single signature also loses which concrete object owns a field.

Implement [Field Selection Merging](https://spec.graphql.org/September2026/#sec-Field-Selection-Merging) before generating result types.

1. Collect occurrences by response key through inline and named fragments. Keep the declaring parent, underlying field, type wrappers, arguments, child sets, conditions and both source locations.
2. Compare **every pair's response shape**, including mutually exclusive branches. Recurse through matching list and non-null wrappers. Scalar and enum leaves must agree. For composite outputs compare overlapping child response shapes recursively.
3. When parents are equal or either parent is abstract, also require the same field name and equivalent arguments, then validate the merged child sets recursively. Distinct concrete parents may use different fields or arguments when the response shape agrees. Do not waive identity checks solely because two interfaces happen to have disjoint implementations today.
4. Compare arguments and input objects independent of key order, preserve list order, and distinguish variable names and literal kinds. Include comparison context in memoization. Keep validation separate from runtime field collection and from printed selection order.
5. For each concrete result branch, group compatible occurrences into one result field. Combine inclusion predicates as alternatives. An unconditional occurrence makes the response key required for that branch. Keep each occurrence's predicates on its child selections. Return the response key, wire name, coordinate, wrapped type, conditional presence, concrete branches and referenced fragments to the caller.

## 4. Executable printer

Add `graphql.print.operation`, `value` and `type_ref`. Version the formatting used for persisted documents. Emit one selected operation plus only its transitive fragments, each once in a stable order. Preserve aliases, variable definitions, defaults, directives and selection ordering, especially mutation order. Keep explicit values and numeric spelling intact. Re-encode decoded strings safely, including block strings. Never inject application values here.

Keep `Tree.original` for source recovery. It cannot print a new DSL tree, combine fragments from several files or reflect an inserted `__typename`. The client decides which transformations to request, then validates the final tree and prints once. Parse printed fixtures back and compare normalized trees, ignoring source spans and equivalent string notation. Use a single UTF-8 representation for sending and hashing. Do not change how the server hashes arbitrary caller-supplied text.

## Regression cases

These cases were originally compared with [GraphQL.js 17.1.0](https://github.com/graphql/graphql-js/tree/a58e1fb9c38e3483ee7ac9380e11cd1715ebe5e6). A fresh comparison ran the server's own compiler and validator alongside the new library using the same dependency revision in a temporary workspace. The first seven decisions still differ. Updating the dependency pin alone leaves the server's validation behavior unchanged. The client should trust the shared validator and preserve errors returned by the endpoint.

| Schema facts and operation | Server at `b80c201` | Shared library at `f5f2c9b` |
| --- | --- | --- |
| `viewer: User`, both leaves `String`. `{ viewer { label: name } viewer { label: other } }` | Accepted | Reject, report both `label` sites |
| `Pet = Dog \| Cat`, both leaves `String`. `{ pet { ... on Dog { sound: bark } ... on Cat { sound: meow } } }` | Rejected | Accept, project `sound` on each branch |
| Same union, `Dog.bark: String` and `Cat.bark: String!`. Select `sound: bark` on both. | Accepted | Reject incompatible wrappers |
| `subscription Sub { type: __typename }` | Accepted | Reject aliased root introspection |
| `subscription Sub($flag: Boolean!) { updates @include(if: $flag) }` | Accepted | Reject conditional root |
| `input Choice @oneOf { name: String id: ID }`. `query Q($key: ID) { id(v: {id: $key}) }` | Accepted | Reject nullable variable with no default in this position |
| `input Search @oneOf { term: String! }` | Accepted | Reject at schema compilation |
| `scalar Slug`, `find(key: Slug!): String`. `{ find(key: "abc") }` | Rejected, GraphQL.js accepted | Strict mode rejects unchecked literals. Opaque mode accepts and records the unchecked literal. |

Retain positive controls for a nullable variable at a defaulted input position and the `Profile` fixture. A disjoint union alias yielding `String` on one branch and `Int` on the other must continue to fail. Add permutations through named fragments, reordered arguments and nested lists, plus a case where an unconditional occurrence and a conditional occurrence select different children.

## Server migration

1. Align the server's GraphQL revision and regenerate its core and HTTP lockfiles. Check a fresh Git consumer that installs the server alongside the DSL. Until then, keep them in separate packages with independent dependency resolution.
2. Adapt `compile_schema` and `prepare` to the shared compiler and validator. Preserve the server's public `Schema`, `Prepared.tree`, fragment indexes, binding IDs within each compilation, `schema_source`, `policy` and public helpers.
3. Compare both validators against the fixtures above. Map standard diagnostics back to `Problem`, invoke custom policies at their existing stage and preserve request-specific authorization and coercion even on cache hits. Verify a field is dispatched once after a compatible merge. Delete duplicate validation after differences are resolved.
4. Run the server's `sh tests/verify.sh`, Git consumer, registered-operation and loopback checks. Re-run the HTML consumer example with generated operations. These are server adoption checks. The client can ship independently.

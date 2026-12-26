# Typed selections

A generated selector returns a `Pick<P,T,R>`. The parent `P` belongs to one
schema namespace and composite type. `T` is the owned result. An
`ObjectReader<R>` implements `graphql_client.Reader<T>` by projecting from
one borrowed response object with the concrete state `R`. The field key
and list and nullability wrappers live in the reader. A pick retains no
selection callback or borrowed schema.

Select a single field for its value, or use the generated `select2` through
`select6` helpers for flat tuples of same-parent picks. `group.and(extra)`
makes a pair containing the previous projection and the new result. In
both cases the reader visits fields in caller order, including repeated
response keys. A callback runs as soon as its selector is called. Reading
the same reply twice never reconstructs the selection.

Run `python3 -B tests/dsl.py` from the repository root to compile a Git
consumer and exercise these contracts in debug and release.


## From schema to request

Full DSL generation writes shared input, enum and scalar conversions next
to `dsl/`. The nested files include `api.blood`, `schema.blood`, grouping
helpers in `selections.blood` and one scope per application composite type.
Argument records, explicit variable factories, custom leaf readers and
directives appear when needed. Use the configured namespace to call them.
Install `graphql_client_dsl` in the application and supply local scalar
codecs in that namespace. The installed runtime is available transitively.

The [starter configuration](../../examples/selectors.json) generates
`sample.catalog` for Profile and `sample.changes` for UpdateUser. See
[the runnable projects](../../README.md#run-the-examples) for the commands.
The isolated examples below use `sample.shop` for each schema in turn.

`Api.new()` compiles embedded validation SDL once. Keep the instance for
subsequent builds. The application needs no schema files, generator,
filesystem or network grant. Schema names, default literals and approved
custom literal identities are visible in the binary. The validation SDL
omits input paths, comments, snapshot metadata and unrelated annotations.
Only the effective OneOf marker changes input validation. The original
generation policy must have accepted each custom literal. Reloading checks
its scalar, coordinate, canonical spelling and multiplicity.

A required argument has its ordinary Blood type. Use `.Omit`, `.Null` or
`.Value(x)` on nullable arguments. A defaulted non-null argument accepts
`.Omit` and `.Value(x)`. Omission leaves the default at the server. Selectors
take a response alias as a separate optional string after their arguments.

`Profile` uses the [two local schema files](../../tests/fixtures/profile/schema/).
A callback builds a selection immediately. The API returns a normal runtime
operation, so a caller can inspect it, decode independently or provide a
transport for `graphql_client.execute(op)`.

```blood
test "dsl profile example automatic arguments" {
    let api = shop.Api.new()?
    let op = api.query("Profile") { q =>
        q.user(.{ id: "42" }) { u =>
            shop.select3(
                u.name(),
                u.nickname("label"),
                u.posts(.{ first: 3 }) { p => p.title() }
            )
        }
    }?
    let raw = graphql_client.RawReply.json("{\"data\":{\"user\":{\"name\":\"Ada\",\"label\":null,\"posts\":[{\"title\":\"hello\"}]}}}")
    let reply = graphql_client.decode_response(op,raw)?
    let row: Option<(str,Option<str>,Vec<str>)> = graphql_client.require_data(reply)?.to_owned()
    assert row is .Some(v) && v.0 == "Ada" && v.1.is_none() && v.2[0] == "hello"
}
```

Every supplied value becomes a variable. Operation directives come first,
then each field's arguments in schema-name order, its directives in call
order and its children. The first free spelling is the wire name, then
`_2`, `_3` and so on. Equal values still receive independent names. Explicit
names are reserved across the entire operation before automatic allocation.

For compatible repeated selections use the generated `_bound` method and a
typed handle. A companion record accepts `.Direct(value)` or
`.Variable(handle)`. An optional third factory argument declares a GraphQL
constant default. Defaults are public document text. Keep private data in
the bound value. Reuse requires the same variable name, type, default and
JSON value. An invalid binding fails locally with a stage and response path.

```blood
test "dsl profile example explicit reuse" {
    let api = shop.Api.new()?
    let id = shop.id_variable("who","private-id")
    let op = api.query("Names") { q =>
        shop.select2(
            q.user_bound(.{ id: .Variable(id.clone()) }) { u => u.name() },
            q.user_bound(.{ id: .Variable(id.clone()) }) { u => u.nickname() }
        )
    }?
    assert op.request().variables().len() == 1
    assert !op.request().document().contains("private-id")
}
```

## Reuse a checked-in fragment

A full `both` target also writes `fragments/`. In the
[combined fixture](../../tests/fixtures/combined/), `UserFields on User`
selects a name, a nullable nickname under `label` and a list of post titles.
Call its generated method on the same target's user scope. The fragment
reads the containing object, so it can share keys with ordinary selections.

```blood
test "dsl combined example direct spread" {
    let api = shop.Api.new()?
    let op = api.query("Card") { q => q.user(.{ id: "42" }) { u =>
        shop.select2(u.name(),u.spread_user_fields(.{ first: 3 }))
    } }?
    let raw = graphql_client.RawReply.json("{\"data\":{\"user\":{\"name\":\"Ada\",\"label\":null,\"posts\":[{\"title\":\"hello\"}]}}}")
    let reply = graphql_client.decode_response(op,raw)?
    let row: Option<(str,shop.UserFieldsFragment)> = graphql_client.require_data(reply)?.to_owned()
    assert row is .Some(("Ada",card)) && card.label.is_none() && card.posts[0].title == "hello"
}
```

The argument record contains the variables used by the fragment and its
descendants. Their declared names are reserved even when a spread is
disabled. Referencing file operations keep their own defaults. The DSL
infers types from the uses and never borrows one operation's default.
An omitted nullable binding still has a declaration, with no JSON member.

```blood
test "dsl combined example bound spread" {
    let api = shop.Api.new()?
    let count = shop.int_variable("first",3)
    let op = api.query("ProfileWithFragment") { q => q.user(.{ id: "42" }) { u =>
        shop.select2(u.spread_user_fields(.{ first: 3 }),
                     u.spread_user_fields_bound(.{ first: .Variable(count.clone()) }))
    } }?
    let file = shop.profile_with_fragment(.{ id: "42", first: 3 })?
    assert op.request().document() == file.request().document()
    assert op.request().variables() == file.request().variables()
}
```

Both occurrences reference one named definition and the same `$first`.
A different name, type, default or value fails locally. Use `include_if`
or `skip_if` on the spread for a conditional `Presence`. Disabled
occurrences keep their place in the document and skip all response reads.
Generated discriminators for abstract types are chosen across the operation.
Use `python3 -B tests/combined.py` to compile both examples and check the
invalid parent, target and argument cases.

## Check the standalone DSL

Run `python3 -B tests/dsl_generation.py` for schema and consumer tests in
both builds, including these examples and a separate instrumented build
that counts actual schema compilations and operation prints.


## Abstract types, conditions and directives

An interface exposes common fields with the interface's nullability.
A union exposes `typename()` and its cases. Each `on_user`-style selector
projects `Branch.Matched(value)` for its type and `Branch.Other(name)` for
any other type, including a future implementation. An unconditional
`typename("kind")` supplies a discriminator for all cases. Otherwise the
builder inserts a hidden, collision-free alias where needed.

`include_if` and `skip_if` bind Boolean variables and produce one
`graphql_client.Presence` around the ordinary value. Pass an optional
name, as in `.include_if(early,.Some("early"))`, to preserve `$early`
in a captured operation. Named conditions follow normal variable reuse rules. A disabled occurrence
is `.Skipped` even if another pick selected that key. Enabled nullable
fields can return `.Present(.None)`. Custom directives are pass-through
and must preserve this response shape. Use `with_directive` on a field or
case, or the operation's `directives` option for a definition. The schema
checks location and repetition. Incremental delivery is unsupported.

With the [interface fixture](../../tests/fixtures/dsl/README.md), an enabled
case can read either a user name or an unfamiliar type name.

```blood
test "dsl models example conditional interface" {
    let api = shop.Api.new()?
    for enabled in [true,false] {
        let op = api.query("Names") { q => q.nodes { n =>
            shop.select2(n.id(), n.on_user { u => u.name() }.include_if(enabled)
                .with_directive(shop.at_tag(.{ label: "public" })))
        } }?
        let body = if enabled {
            "{\"data\":{\"nodes\":[{\"id\":\"1\",\"_gql_type\":\"User\",\"name\":\"Ada\"},{\"id\":\"2\",\"_gql_type\":\"Team\"}]}}"
        } else {
            "{\"data\":{\"nodes\":[{\"id\":\"1\"}]}}"
        }
        let reply = graphql_client.decode_response(op,graphql_client.RawReply.json(body))?
        let rows = graphql_client.require_data(reply)?
        assert rows[0].0 == .Some("1")
        if enabled {
            assert rows[0].1 is .Present(.Matched("Ada"))
            assert rows[1].0 == .Some("2") && rows[1].1 is .Present(.Other("Team"))
        } else {
            assert rows[0].1 is .Skipped
        }
    }
}
```


## Inspection and limits

`op.request().document()` borrows the exact printer-format-1 text carried
by the JSON request. Copy that string to export it. The document includes
variable declarations and any explicit constant defaults. Bound values,
extensions and transport metadata stay separate. `inspect(op.reader())`
lends the owned definitions and referenced schema coordinates. Query and
mutation operations use the same runtime error and response model.

`SchemaLimits` defaults to 32 MiB of SDL, 100,000 definitions, 10 million
work units and 10 issues. `Options.limits` applies to one construction.
The inclusive defaults are 64 levels, 10,000 selections, 10,000 directives,
10,000 supplied arguments, 1 MiB of encoded argument values, 10,000 variable
definitions and 1,024 bytes per name. Repeated explicit uses count separately
towards argument and binding byte limits. Each validation and analysis pass
has one million work units, with 100,000 field pairs, 100,000 analysis
records, 10 retained issues and a separate 1 MiB printer allowance.
Setting `issues` to zero still rejects invalid documents.

`Options.request` carries the [runtime limits](../runtime/README.md).
JSON escaping, variable bindings and extensions contribute to request bytes.
Increase that budget separately from the printer limit if needed.
A construction failure returns a `BuildError` with a stage and code, and
a response path or coordinate where available. Only `execute` sends a
request. A failed mutation is never automatically retried.

```blood
test "dsl updates example inspect a mutation" {
    let api = shop.Api.new()?
    let op = api.mutation("UpdateUser") { m =>
        m.update_user(.{ patch: .{ id: "42", nickname: .Null }, notify: false }) { u => u.id() }
    }?
    let info = graphql_client_dsl.inspect(op.reader())
    assert info.variables.len() == 2 && info.coordinates.contains("Mutation.updateUser")
    provide { graphql_client.Recording([.Ok(graphql_client.RawReply.json("{\"data\":{\"updateUser\":{\"id\":\"42\"}}}"))]) } {
        let reply = graphql_client.execute(op)?
        assert reply.data is .Value("42") && graphql_client.RecordingLog.request_count() == 1
        let tiny = try api.query("TooSmall",.{ limits: .{ print_bytes: 1 } }) { q => q.health() }
        assert tiny is .Err(e) && e.stage == .Print && graphql_client.RecordingLog.request_count() == 1
    }
}
```

# Schema-only fixture

The split SDL and the saved strict introspection result describe the same
application schema. There are no operation files. The query root is `Read`.
`Mutation` is an ordinary object. `Watch` is a subscription root and has no
single-response execution method. Use an opaque mapping for `Token`, which
appears only on `Unused.token`.

Keep the recursive manager, the extension on `User`, both spellings of
`userID` and the `Api` and `API` objects when editing the fixture. The tests
also depend on `Node.id` being nullable while `User.id` is required, the
empty implementation set of `Future` and the `Pet` union. `Lookup` is OneOf.
`Defaults` distinguishes an absent default from an explicit null, false and
a nested list.

Review edits to both schema descriptions independently. The snapshot
flattens the extension and includes an unrelated `extensions` member.
Neither that metadata nor the SDL comment may enter the validation payload.
Run `python3 -B tests/dsl_generation.py` to compare the sources and execute
the same [selections](../../dsl_generated/models_tests.blood) against both
generated clients. The [publication checks](../../dsl_publication.py) also
reorder and relocate the SDL, convert it to CRLF and remove it before the
snapshot-only check.

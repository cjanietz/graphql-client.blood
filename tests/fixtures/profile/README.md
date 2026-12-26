# Profile reference

The fixtures are inputs to verification and stay unchanged during normal runs.

- `schema/root.graphqls` and `schema/posts.graphqls` define the query root, user, extension and post. `schema/introspection.json` is an independent strict snapshot of the same declarations.
- `operations/profile.graphql` selects a name, an aliased nickname and post titles. `operations/profile_with_fragment.graphql` spreads `fragments/user_fields.graphql` twice. The fragment must print once and must never leak into the standalone query.
- [The constructed document](../../integration/constructed_tests.blood) uses no operation file, parser or expected text.
- `expected/request.json` contains the canonical query and separate JSON variables. `expected/operation.sha256` covers only the decoded query, with no trailing newline. `expected/response.json` requires an explicit null alias.

Run `python3 -B tests/reference.py` from the repository root to verify the recorded bytes, digest, variables and response. The check also removes the digest and changes the response in temporary copies to exercise failure reporting.

## Intentional changes

Review changes to the schema, operation or printer version before editing expectations. Update both schema forms together, inspect the printed document and adjust the hand-built tree independently. Recompute the digest from the UTF-8 bytes of the decoded query with an independent SHA-256 tool. Review the request, response and hash diffs together and update the matching contract checks in [reference.py](../../reference.py). Run the full verification suite before accepting new expectations.

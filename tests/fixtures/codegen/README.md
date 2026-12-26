# Shared types fixture

Review the two SDL files and the saved `__schema` as separate descriptions of
the same application types. The snapshot flattens the extension into `Patch`.
Retain the strict input flags, type wrappers and GraphQL default strings when
updating it. The two operations share `Summary`. Only `ReadItem` selects the
union, where each branch contributes a different result conversion.

`expected/*.json` contains hand-authored input values, including omission and
explicit null. Change these by reasoning from the wire schema and consumer
calls. No test rewrites them or obtains them from a generated encoder. Check
the source snapshots separately for public name, type and conversion changes.
Run `python3 -B tests/codegen.py` and the full verification suite after
reviewing any fixture change.

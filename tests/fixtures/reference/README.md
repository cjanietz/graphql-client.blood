# Executable reference cases

The checked-in results come from GraphQL.js 17.1.0 at
[a58e1fb](https://github.com/graphql/graphql-js/tree/a58e1fb9c38e3483ee7ac9380e11cd1715ebe5e6).
The reviewed npm package integrity is
`sha512-JKCOa7rSQNrket/JFhuua86hljUO+IIpyUHfKxlKD6FEfbrLX8jc1FDrA0KPKI+s8OspBCF/5npYccAICHXPpQ==`.

The first seven operations cover duplicate and nested spreads, aliases,
field order, conditional merging, nested list types and disjoint branches.
The next six must fail for conflicts, a weak variable type or a cycle.
GraphQL.js accepts the final literal for the custom scalar `Slug`. The client
requires explicit approval. The harness checks the strict rejection and the
opted-in result separately.

The structure records kind, role, scalar text and ordered children. The
client re-parses its finalized operation before comparison. Printer bytes
are checked separately by the Profile and replay tests. Run
`python3 -B tests/combined.py` at the repository root to verify the corpus
offline. Neither Node nor npm is part of verification.

For optional independent review with the pinned package already installed,
run `node review.cjs | diff -u graphql-js.json -` from this directory. The
review program writes to standard output only. Examine any diff before
changing the reference.

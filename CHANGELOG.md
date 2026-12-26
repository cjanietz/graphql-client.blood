# Changelog

## 0.1.0 · Unreleased

The first candidate supports typed queries and mutations on Blood 0.0.20.
For installation, verification and rollback see the
[release notes](docs/releases/0.1.0.md).

### Authoring

- Generate named factories and selected records from schema and executable
  documents, or generate a schema-wide selection API without documents.
- Set `mode` to `both` for one namespace containing both APIs. The two
  paths reuse input types and codecs and preserve existing operation names.
- Reuse a named fragment as a typed selector. Compatible occurrences share
  variables, keep separate projections and emit one definition per name.
- Export a completed selection for review and regenerate a runtime-only
  operation from that document.

### Execution

- Execute through an application transport, the recorder or the optional
  single-attempt HTTP adapter. Read partial data and errors together or
  require a complete response.
- Existing M6 callers with exhaustive transport matches need `Rejected`
  and `ReplyTooLarge`. The latter maps to `Error.Limit(.ReplyBytes)`.
- Native TLS in Blood 0.0.20 is pre-alpha and unaudited. Do not rely on it
  for production connections.

### Generation and verification

- Generate or check combined files as one owned set. A full run can promote
  a shared, operations or DSL inventory. Use a separate root for narrowing.
- Exercise all three modes, five downstream installations, the HTML directory,
  offline reference cases and isolated server and HTTP failure paths.
- Compare [generation, compilation and runtime costs](docs/dsl-measurements.md)
  on Profile and recursive schemas.

This candidate excludes subscription execution, incremental delivery,
persisted operations, client-side caching, remote schema acquisition and
watch mode.

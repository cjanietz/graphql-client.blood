# Candidate report for 0.1.0

Copy this checklist to the release evidence directory outside the checkout.
The initial status is **unverified**. Keep the underlying logs for review.
Use the [candidate instructions](0.1.0.md#verify-the-candidate) to collect evidence.

| Evidence | Record |
| --- | --- |
| Source | Full checkout commit and tree, clean status, release notes and changelog |
| Toolchain | Blood version and store, Clang, Python, OS and architecture |
| Compatibility | All five package names, versions and subpaths, generator and printer formats, inventory versions |
| Locked inputs | SHA-256 of workspace, server, HTTP server and directory locks before and after both runs |
| Verification | Fresh and cached exit statuses, debug and release suite counts, zero-selection controls, unchanged tracked inputs and cleanup |
| Measurements | [Baseline](../dsl-measurements.md), source state, both JSON reports and comparison result |
| Local snapshot | Separate fixture revision, five installation results and distribution rejection controls |
| Published source | HTTPS repository and exact full commit, fresh cache, local URL permission disabled, five-installation JSON evidence |
| CI and tag | CI run URL and commit, advertised tag and resolved commit if present |
| Decision | Failed or unavailable checks, last verified revision if any, rollback path and release recommendation |

A local snapshot cannot satisfy the published source row. Record unavailable
evidence explicitly. Never infer a successful release from an empty report.

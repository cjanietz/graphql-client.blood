# blood-gql

Build the offline command with Blood 0.0.20 from the workspace root. The frozen
build uses the definitions accepted by `blood check`.

```sh
blood pkg fetch
blood check
blood --frozen build blood_gql.main --release -o /tmp/blood-gql
```

Copy the [Profile fixture](../../tests/fixtures/profile/README.md) to a scratch
directory. Save the first [configuration example](../../pkg/codegen/README.md)
there as `graphql-client.json`. Run these commands from that directory.

```sh
/tmp/blood-gql generate --config graphql-client.json --target shop
/tmp/blood-gql check --target shop
```

For `mode: "operations"` these commands generate the full client by default.
The [Profile example](../../pkg/codegen/README.md#named-operations) uses this tree.

```text
generated/shop/
  .blood-gql-files.json
  scalars.blood
  operations/
    profile.blood
    profile_with_fragment.blood
```

Inputs, enums and other shared conversions get their own files when needed.
Each operation owns a typed result, reader, factory and any variable bindings.
Add `--shared-only` to either command for shared types and conversions in
`operations`, `dsl` or `both` mode. The full DSL and combined emitters are
unavailable. A batch that requests either exits 2 before publication. Select
one operations target with `--target` to generate it independently.

| Exit status | Meaning |
| --- | --- |
| 0 | Generation succeeded or the check found current output |
| 1 | Check found only drift, including a missing directory on first use |
| 2 | Usage, configuration, analysis, limit, ownership or I/O error |

`--config PATH` defaults to `graphql-client.json` in the working directory.
All project paths are relative to the configuration directory. `--target NAME`
selects a single target after global configuration and output ownership checks.
An unselected target's sources are never opened. Without the flag, targets run in
name order. `check` never creates directories, locks or temporary files.

Use `*` within a component or `**` for zero or more directories. Matched files are
deduplicated and sorted. Output trees are excluded. Use a single `.json` match
for introspection and all other schema matches for SDL. Keep paths local, with
no symlink components, parent traversal, absolute paths or URLs. Project paths
allow 4,096 bytes and 64 components. Discovery allows 100,000 directory states
and entries per target, in addition to the configured source and byte limits.
Output paths must be separate, including after case folding. The executable needs
only environment arguments, local files and standard streams. No endpoint, host
compiler or application code is used.

## Reviewing and recovering output

Commit the generated sources with `.blood-gql-files.json`. Shared-only output
uses version 1. Full output uses version 2 with scope `full`, generator
compatibility version 1 and GraphQL printer version 1. It records the target
name and a sorted list of source paths, roles (`shared` or `operation`) and
BLAKE3 hashes over exact bytes. A file is owned only when its
inventory entry, hash and generated marker agree. An identical but unowned file
still causes a conflict. Review local edits and move them aside before regenerating.
A valid inventory lets generation repair missing files. If the inventory was lost,
restore the matching version from source control or move the remaining generated
files aside and review the new set.

### Upgrade from shared files

Start from an intact shared directory. Save its sources and inventory together.
For the Profile example, run the following from the configuration directory.
The first full check reports the missing operations and exits 1.

```sh
/tmp/blood-gql generate --shared-only --config graphql-client.json --target shop
/tmp/blood-gql check --shared-only
/tmp/blood-gql check --target shop
/tmp/blood-gql generate --target shop
/tmp/blood-gql check --target shop
```

Review the new operation files and inventory together. Promotion preserves
unchanged sources. After promotion a `--shared-only` check covers just the
shared subset. It can pass while operation documents have changed. A current
shared generation leaves the full inventory intact. A shared-only update that
would change this subset exits 2. Run full generation to keep the readers and
conversions in sync.

To undo promotion, check the full tree, verify the recorded hashes and markers
and remove only the newly owned operation files. Restore the previously saved
shared files and matching inventory together with the previous caller and CI
command. Keep unrelated files. Run `check --shared-only` against the original
inputs to verify restoration.

### Recover from write failures

Run one writer per project. Generation compares all selected targets before it
stages anything. It stages on each destination filesystem, rechecks ownership,
moves changed originals into `.blood-gql-stage` and publishes all inventories last.
Unchanged sources and unrelated files stay in place. A failed write triggers
reverse-order recovery. This handles reported I/O errors. Readers can observe
intermediate states, and a crash or a concurrent directory replacement may
require manual recovery.

If recovery reports `original retained at`, stop other writers and preserve the
whole output tree, including hidden files. Each line identifies the target,
destination and original backup.

1. Move any failed new destination to a separate safe location. Inspect the
   reported backup and move it back to the exact destination on that line.
2. Repeat for every reported original, including any affected inventory.
   Verify the old file set together. Remove an empty staging directory with
   `rmdir`. Keep any unexplained staging files until they have been reviewed.
3. Run `check` for a full inventory or `check --shared-only` for a shared one.
   Drift can be expected against newer schemas.
   After reviewing the inputs, regenerate and run the check again.
4. A message stating that publication succeeded but cleanup failed means
   the new files were installed. Check the current inventory before disposing
   of any retained backups.

To retire a target, run the check against its last matching configuration,
review the inventory, and remove only the listed files that still have their
recorded hashes and marker. Remove its inventory last. Keep hand-written
files and the directory if it is still in use.

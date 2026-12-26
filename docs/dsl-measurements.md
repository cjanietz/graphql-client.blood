# GraphQL client measurements

Two offline release runs produced the same file counts, UTF-8 bytes by
role, request digests and decoded values. The named operations for the
two walks total 9,511 bytes including shared sources on either ring.
The DSL has 11 scopes on the smaller schema and 131 on the larger one.
Each API serves both walk depths without generating another tree.

## Reproduce the measurements

Start at the repository root with Blood 0.0.20, Clang, Git and Python 3.9
or newer on macOS or Linux. Only acquisition needs network access.

```sh
blood pkg fetch
results=$(mktemp -d "${TMPDIR:-/tmp}/blood-measure.XXXXXX")
python3 -B tests/dsl_benchmark.py > "$results/first.json"
python3 -B tests/dsl_benchmark.py --compare "$results/first.json" > "$results/second.json"
python3 -B tests/benchmark_structure.py
```

The [benchmark](../tests/dsl_benchmark.py) builds the CLI once per run.
It records the source state as a SHA-256 over relative paths and file
digests for workspace sources, the lock, Profile fixtures and the
measurement program. An incomplete report, a failed child process or a
different request, result, toolchain or source state fails comparison.
Timing and memory differences remain visible without imposing a threshold.

The [first report](measurements/run-1.json) and [second report](measurements/run-2.json)
contain all per-role counts and all five measured samples. Both used
source state `6385303a8c8f11fa60955699f3f479c548f3412f0e358e3d71ab46251031cb95`,
Blood 0.0.20 (`9858feae`, store `c0ae8ad1`), Apple Clang 21.0.0 and
Python 3.11.14 on macOS 27.2.1 arm64, Apple M4 Max with 48 GiB memory.
Pairs below are **first run / second run**.

## Generation, compilation and initialization

Each run uses one new project per mode and schema. Generation measures
the release CLI through publication. Source totals exclude the inventory.
Compilation measures `blood --frozen build sample.main --release` after
offline resolution and checking. Both durations include process startup.
Peak resident memory is the child `wait4` high-water mark, converted from
bytes on macOS or KiB on Linux to MiB. Initialization measures `Api.new()`
once per measured runtime process. Standalone operations have no such
phase, represented by `null` in JSON.

| Schema | Mode | Files | Bytes | Generate ms | Peak MiB | Compile s | Peak MiB | Init ms |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Profile | operations | 2 | 4,100 | 57.2 / 53.9 | 3.7 / 3.7 | 1.13 / 1.21 | 690.3 / 697.0 | n/a |
| Profile | dsl | 9 | 13,394 | 5.9 / 6.3 | 4.0 / 4.0 | 1.95 / 1.80 | 712.9 / 705.7 | 0.121 / 0.125 |
| Profile | both | 10 | 16,475 | 6.7 / 6.2 | 4.1 / 4.1 | 1.77 / 1.74 | 705.6 / 713.0 | 0.119 / 0.142 |
| 8 | operations | 3 | 9,511 | 30.3 / 5.5 | 3.9 / 4.0 | 1.44 / 1.25 | 697.9 / 681.8 | n/a |
| 8 | dsl | 17 | 31,319 | 8.0 / 7.5 | 4.3 / 4.3 | 1.99 / 1.85 | 721.4 / 677.3 | 0.150 / 0.150 |
| 8 | both | 19 | 40,411 | 9.3 / 9.4 | 4.4 / 4.4 | 1.89 / 1.88 | 754.2 / 701.1 | 0.136 / 0.149 |
| 128 | operations | 3 | 9,511 | 4.9 / 5.6 | 5.0 / 5.0 | 1.24 / 1.26 | 676.1 / 688.4 | n/a |
| 128 | dsl | 137 | 291,127 | 40.9 / 38.7 | 8.5 / 8.5 | 2.21 / 1.84 | 699.6 / 721.1 | 0.364 / 0.391 |
| 128 | both | 139 | 300,219 | 376.1 / 43.0 | 8.5 / 8.6 | 1.72 / 1.81 | 758.6 / 698.9 | 0.364 / 0.391 |

Each build column represents one observation per run. In particular,
generation for 128 nodes in combined mode varied from 376.1 ms to 43.0 ms.
Treat these as local observations. Re-measure on the same host before
drawing conclusions about a change.

## Construct and decode

The [fixtures](../tests/benchmark_cases.py) use the reference Profile or
extend its schema with a ring whose nodes have an ID, a link to the next
type and a list of children. The eight-link walk wraps around on eight
nodes. The DSL projects use no operation files. Combined clients exercise
the factory and selector on the same data.

The [measurement host](../tests/dsl_benchmark/main.blood) runs one warm-up
process and five measured processes. Each process constructs 200 operations
per caller and separately decodes 200 fixed replies with one prepared reader.
The table reports median microseconds per construction and median replies
per second. The timed loops include full wire comparisons and typed result
checks. The host checks Ada, a null label and hello for Profile, and `id-1`
and `id-8` on the walks. Each phase returns a count and byte checksum.
No network call or resolver runs in these loops.

| Schema | Mode | Caller | Operation | Build µs/op | Typed replies/s |
| --- | --- | --- | --- | ---: | ---: |
| Profile | operations | factory | Profile | 0.35 / 0.34 | 1,491,146 / 1,553,398 |
| Profile | dsl | selector | Profile | 12.79 / 12.95 | 1,398,601 / 1,391,304 |
| Profile | both | factory | Profile | 0.34 / 0.38 | 1,435,410 / 1,272,532 |
| Profile | both | selector | Profile | 12.25 / 14.18 | 1,480,571 / 1,331,115 |
| 8 | operations | factory | WalkOne | 0.13 / 0.12 | 1,954,404 / 2,038,217 |
| 8 | operations | factory | WalkEight | 0.14 / 0.13 | 785,469 / 832,612 |
| 8 | dsl | selector | WalkOne | 6.42 / 6.97 | 1,841,909 / 1,747,992 |
| 8 | dsl | selector | WalkEight | 20.76 / 21.50 | 722,674 / 687,481 |
| 8 | both | factory | WalkOne | 0.13 / 0.15 | 1,888,271 / 1,689,546 |
| 8 | both | factory | WalkEight | 0.14 / 0.15 | 747,197 / 666,112 |
| 8 | both | selector | WalkOne | 6.10 / 6.81 | 1,924,613 / 1,724,762 |
| 8 | both | selector | WalkEight | 19.43 / 21.43 | 740,741 / 658,165 |
| 128 | operations | factory | WalkOne | 0.13 / 0.13 | 1,904,762 / 1,926,170 |
| 128 | operations | factory | WalkEight | 0.13 / 0.14 | 779,475 / 782,650 |
| 128 | dsl | selector | WalkOne | 6.25 / 6.89 | 1,883,842 / 1,716,120 |
| 128 | dsl | selector | WalkEight | 19.69 / 21.50 | 733,382 / 677,583 |
| 128 | both | factory | WalkOne | 0.13 / 0.14 | 1,821,643 / 1,679,487 |
| 128 | both | factory | WalkEight | 0.14 / 0.15 | 747,898 / 695,955 |
| 128 | both | selector | WalkOne | 6.21 / 6.82 | 1,934,704 / 1,762,115 |
| 128 | both | selector | WalkEight | 19.89 / 21.19 | 746,500 / 703,916 |

## What CI checks

The [untimed checks](../tests/benchmark_structure.py) verify one scope per
composite, one schema load per API and one final print per successful
construction. Adding a ring leaves the standalone Profile sources unchanged.
Two uses of a branching fragment retain both spreads and only one definition
of their common leaf. Graph work, spread count and print limits must fail
at the expected stage. A generation allowance one byte short must leave
the entire tree unchanged and the exact allowance must pass a read-only
check. A changed timing alone cannot fail this suite.

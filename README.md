# blood-etl

A local ETL command line tool with bounded memory, typed transformations and resumable pipelines. It moves CSV and JSONL data into files, SQLite and PostgreSQL from a single executable, written in [Blood](https://github.com/anomalyco/blood).

[![CI](https://github.com/VickCG/blood-etl/actions/workflows/ci.yml/badge.svg)](https://github.com/VickCG/blood-etl/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/VickCG/blood-etl?include_prereleases)](https://github.com/VickCG/blood-etl/releases)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

**Status: alpha.** Use it to evaluate, keep your source data and expect plan and checkpoint formats to change.

**2 GiB of JSONL · 6.75 MiB peak RSS · 30 successful resumes.** In the [alpha.1 recovery test](docs/recovery.md#release-v010-alpha1), we interrupted one pipeline 30 times. After the final restart, every output file matched the uninterrupted run byte for byte.

**Faster in alpha.2**
In the [1 GB benchmark](#performance), the build that alpha.2 is made from processed **1 GB of CSV in 4.65–4.67 seconds** on a one-CPU quota. It trimmed, cast, uppercased and filtered rows, then wrote the matches as JSONL. Peak process memory stayed **below 5 MiB** on both runners.

## Install

The release runs on Linux x86-64 with an x86-64-v3 CPU (Intel Haswell, AMD Excavator or newer) and glibc 2.38 or later, such as Ubuntu 24.04 or Debian 13. Blood and a compiler are not needed.

```sh
version=v0.1.0-alpha.2
name=blood-etl-$version-linux-x86_64-v3
base=https://github.com/VickCG/blood-etl/releases/download/$version
curl -fsSLO "$base/$name.tar.gz"
curl -fsSLO "$base/SHA256SUMS"
sha256sum -c SHA256SUMS
tar -xzf "$name.tar.gz"
cd "$name"
```

## First pipeline

[The quickstart](docs/quickstart.md) walks through choosing columns, checking a plan, finding rejected rows and resuming. From the directory of the unpacked archive, or from a checkout with the executable at its root:

```sh
cd examples/typed-stores
mkdir out
../../blood-etl run plan.yaml
cat out/part-0.jsonl
```

## Example input and output

The input, `stores.csv`:

```csv
active,price,name
true,1.25, abc
false,0,xyz
```

The name `abc` is padded with a space on both sides. [The plan](examples/typed-stores/plan.yaml) selects and renames three columns, trims them, casts price to a number and active to a boolean, upper-cases the store name and keeps active rows. The output is one row:

```json
{"store":"ABC","price":1.25,"active":true}
```

The run prints a summary with `"rows":2,"filtered":1`. Running the same command again checks the committed output and changes nothing. Keep the plan, the input and `out` together: a changed plan or input is refused.

## Transformations

| Transformation | Behaviour |
| --- | --- |
| Select and rename | Keep listed fields in order, under new names, from [a wider CSV](docs/typed-pipelines.md#selecting-columns-from-a-wider-csv) too |
| Trim and required | Trim before checking. A required field rejects null and empty values |
| Casts | `string`, `integer`, `float`, `decimal` and `boolean`. `decimal` keeps every digit, for money |
| Casing and default | Upper or lower case for strings, a value for a missing JSONL field |
| Filter | Keep rows whose field equals a value |
| Rejects | Bad rows go to `reject-N.jsonl` with a row number and code, without their content |

Null, empty string, zero and a missing field stay distinct. See [typed pipelines](docs/typed-pipelines.md) and [string pipelines](docs/pipelines.md).

## Connectors

| Target or source | Needs on PATH | Commands |
| --- | --- | --- |
| CSV and JSONL files | nothing | `run PLAN` |
| SQLite | nothing, it is built in | `sqlite-load`, `sqlite-load-columns`, `sqlite-export` |
| PostgreSQL | `psql` (tested with 16) | `pg-load`, `pg-load-columns`, `pg-export` |
| Parquet | DuckDB CLI (tested with 1.4.3) | `parquet` |
| Tables in Word `.docx` files, in the development build | nothing, it is built in | `docx-export` |

A [version 3 plan](docs/unified-pipeline.md) runs one CSV or JSONL file into a PostgreSQL or SQLite table with a single `run` command. Limits and recovery are described in [connectors](docs/connectors.md).

## Commands

| Command | Action |
| --- | --- |
| `validate PLAN` | Check a plan without running it |
| `preview PLAN` | Print a bounded sample of the output without writing anything |
| `run PLAN` | Run or resume a pipeline or a job that loads a table. `--progress` reports on standard error |
| `refresh PLAN` | [Add new monthly files](docs/refresh.md) to an export without redoing the old ones |
| `inspect DIR` | Show the checkpoint of an output directory |
| `run INPUT.jsonl DIR` | Run the [legacy fixed-schema runner](docs/legacy-runner.md) |
| `sqlite-load FILE DB`, `sqlite-export DB DIR` | Transfer to and from SQLite |
| `pg-load FILE TABLE`, `pg-export TABLE DIR` | Transfer to and from PostgreSQL |
| `pg-load-columns FILE TABLE`, `sqlite-load-columns FILE DB TABLE` | Load JSONL into [table columns](docs/connectors.md#table-columns) |
| `parquet FILE DIR` | Convert a JSONL file to Parquet |
| `docx-export FILE DIR TABLE` | [Export a table of a Word document](docs/connectors.md#word-documents) to JSONL |

Exit codes: 0 success, 1 run failure, 2 invalid usage or plan, 3 completed with rejected rows.

## Checkpoints and recovery

A run publishes each output part and its rejects durably before it records the input position. After a crash, run the same command again. Resume checks the plan, the source file and the checksum of committed output, and refuses on any mismatch. It never resets or overwrites a directory on its own.

The alpha.1 build also passed [829 disk-full trials](docs/recovery.md#release-v010-alpha1-1) across eight commands. Each trial checked that committed output survived and that retrying after freeing space produced the expected result.

## Upgrade, back up and roll back

- Finish or discard running jobs before you replace the executable. Checkpoints of one alpha release may not be readable by the next.
- Back up a job by copying its whole output or `state` directory while no run is using it, together with the plan and the input.
- To roll back, run the previous executable against the backup. The first release has no earlier version: keep your source files and delete the output directory to start over.
- A resume needs the same input file. A copy of the input has a new identity and is refused, so restore outputs and rerun into an empty directory when the input was replaced.

## Performance

The [1 GB benchmark](https://github.com/VickCG/blood-etl/actions/runs/52444970690) compared the SIMD build with the previous `dev` build on the same runners. The combined transformation ran **3.0× faster on AMD** and **3.6× faster on Intel**.

| CSV workload | AMD EPYC 9V45 | Intel Xeon 6973P-C |
| --- | ---: | ---: |
| Trim, cast, uppercase and filter → JSONL | **215.1 MB/s** | **214.1 MB/s** |
| Keep half the rows → JSONL | 190.1 MB/s | 188.7 MB/s |
| CSV → CSV | 140.3 MB/s | 138.7 MB/s |
| CSV → JSONL | 113.8 MB/s | 129.5 MB/s |

The [suite](benchmarks/suite_benchmark.py) measured input bytes per second using the median elapsed time of five runs on synthetic data. Both runners used Blood 0.0.25, a one-CPU quota, 512 MiB of memory and no swap. Every output passed its digest check. Peak RSS measures process memory and excludes the filesystem cache.

Against DuckDB 1.4.3 under one CPU and 512 MiB, the alpha.2 build was [1.4–2.3 times faster on two 1 GB CSV jobs](docs/benchmarks.md#baseline-against-duckdb-2026-12-29) in a virtual machine and used about 5 MiB against 100–125 MiB. This is not general: an [earlier build on another workload](docs/benchmarks.md) took 2–5 times as long as DuckDB, and the unreleased build is [2.5 times slower on JSONL with large escaped strings](docs/benchmarks.md#the-build-with-column-selection-2026-12-29).

## Limitations

- Inputs must be finite files that do not change during a run.
- One process writes to an output directory on a trusted local filesystem.
- A record is at most 1 MiB.
- Power loss and network filesystems are untested.
- The executable is dynamically linked against glibc. There is no macOS, Windows or ARM64 build.
- Rows a version 3 plan already loaded stay when a later row fails.
- v0.1.0-alpha.1 refuses a job once alpha.2 has committed a part over 10 MiB to it.

## Build from source

Needs [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25) and Clang 16 or later on Linux x86-64.

```sh
blood pkg fetch
blood build --release -o blood-etl
```

## Documentation

The [engineering guide](docs/engineering.md) describes the design and the [structure rules](.claude/rules/project-structure.md) say where code goes. Notable changes are in the [changelog](CHANGELOG.md). Links to files that the release archive does not contain work [on GitHub](https://github.com/VickCG/blood-etl).

```text
src/          Blood sources: core, formats, transforms, config, storage, runner, connectors, cli
tests/        Python integration tests
benchmarks/   Performance scripts
examples/     Runnable plans and input files
docs/         Contracts, connectors, recovery and the engineering guide
experiments/  Raw benchmark and recovery results
scripts/      Repository checks and release packaging
site/         Landing page, a separate Blood package
```

## Contributing and license

To contribute, start with [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in [SECURITY.md](SECURITY.md).

[Apache License 2.0](LICENSE). Copyright notice: [NOTICE](NOTICE). Licenses of code compiled into the executable: [third-party notices](THIRD-PARTY-NOTICES.md).

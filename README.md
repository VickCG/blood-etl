# blood-etl

A local ETL command line tool with bounded memory, typed transformations and resumable pipelines. It moves CSV and JSONL data into files, SQLite and PostgreSQL from a single executable, written in [Blood](https://github.com/anomalyco/blood).

[![CI](https://github.com/VickCG/blood-etl/actions/workflows/ci.yml/badge.svg)](https://github.com/VickCG/blood-etl/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/VickCG/blood-etl?include_prereleases)](https://github.com/VickCG/blood-etl/releases)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

**Status: alpha.** Use it to evaluate, keep your source data and expect plan and checkpoint formats to change.

- **What it solves:** cleaning and moving a large local file on one machine without a server, a cluster or a language runtime. A run reads in bounded batches, writes checkpoints and continues from the last durable batch after a crash or a kill.
- **Install:** download one Linux archive.
- **First pipeline:** `blood-etl run plan.yaml`.

## Install

The release runs on Linux x86-64 with an x86-64-v3 CPU (Intel Haswell, AMD Excavator or newer) and glibc 2.38 or later, such as Ubuntu 24.04 or Debian 13. Blood and a compiler are not needed.

```sh
version=v0.1.0-alpha.1
name=blood-etl-$version-linux-x86_64-v3
base=https://github.com/VickCG/blood-etl/releases/download/$version
curl -fsSLO "$base/$name.tar.gz"
curl -fsSLO "$base/SHA256SUMS"
sha256sum -c SHA256SUMS
tar -xzf "$name.tar.gz"
cd "$name"
```

## First pipeline

From the directory of the unpacked archive, or from a checkout with the executable at its root:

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
| Select and rename | Keep listed fields in order, under new names |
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

A [version 3 plan](docs/unified-pipeline.md) runs one CSV or JSONL file into a PostgreSQL or SQLite table with a single `run` command. Limits and recovery are described in [connectors](docs/connectors.md).

## Not yet released

A build from this source also writes zstd-compressed output (`jsonl.zst` or `csv.zst`) and loads several tables from one version 3 plan with `streams`. Neither is in v0.1.0-alpha.1. See the [changelog](CHANGELOG.md).

## Commands

| Command | Action |
| --- | --- |
| `validate PLAN` | Check a plan without running it |
| `run PLAN` | Run or resume a pipeline or a job that loads a table |
| `inspect DIR` | Show the checkpoint of an output directory |
| `run INPUT.jsonl DIR` | Run the [legacy fixed-schema runner](docs/legacy-runner.md) |
| `sqlite-load FILE DB`, `sqlite-export DB DIR` | Transfer to and from SQLite |
| `pg-load FILE TABLE`, `pg-export TABLE DIR` | Transfer to and from PostgreSQL |
| `pg-load-columns FILE TABLE`, `sqlite-load-columns FILE DB TABLE` | Load JSONL into [table columns](docs/connectors.md#table-columns) |
| `parquet FILE DIR` | Convert a JSONL file to Parquet |

Exit codes: 0 success, 1 run failure, 2 invalid usage or plan, 3 completed with rejected rows.

## Checkpoints and recovery

A run publishes each output part and its rejects durably before it records the input position. After a crash, run the same command again. Resume checks the plan, the source file and the checksum of committed output, and refuses on any mismatch. It never resets or overwrites a directory on its own.

Before this release, the released executable was killed 30 times on a 2 GiB input with one CPU, 512 MiB of memory and no swap, and every output file matched an uninterrupted run. It was also run out of disk space. Details and limits are in [recovery](docs/recovery.md).

## Upgrade, back up and roll back

- Finish or discard running jobs before you replace the executable. Checkpoints of one alpha release may not be readable by the next.
- Back up a job by copying its whole output or `state` directory while no run is using it, together with the plan and the input.
- To roll back, run the previous executable against the backup. The first release has no earlier version: keep your source files and delete the output directory to start over.
- A resume needs the same input file. A copy of the input has a new identity and is refused, so restore outputs and rerun into an empty directory when the input was replaced.

## Speed

blood-etl is not the fastest tool for this work. On 2026-12-28, built from commit 58efbc2 on a 2-vCPU virtual machine with one CPU and 512 MiB of memory, it was 2 to 5 times slower than DuckDB and used less than a tenth of its memory. Method and raw results are in [benchmarks](docs/benchmarks.md). That commit is older than this release.

## Limitations

- Inputs must be finite files that do not change during a run.
- One process writes to an output directory on a trusted local filesystem.
- A record is at most 1 MiB.
- Power loss and network filesystems are untested.
- The executable is dynamically linked against glibc. There is no macOS, Windows or ARM64 build.
- In v0.1.0-alpha.1 a version 3 plan loads one table. Rows already loaded stay when a later row fails.

## Build from source

Needs [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25) and Clang 16 or later on Linux x86-64.

```sh
blood pkg fetch
blood build --release -o blood-etl
```

## Documentation

The [roadmap](ROADMAP.md) lists what comes next, the [engineering guide](docs/engineering.md) describes the design and the [structure rules](.claude/rules/project-structure.md) say where code goes. Notable changes are in the [changelog](CHANGELOG.md). Links to files that the release archive does not contain work [on GitHub](https://github.com/VickCG/blood-etl).

```text
src/          Blood sources: core, formats, transforms, config, storage, runner, connectors, cli
tests/        Python integration tests
benchmarks/   Performance scripts
examples/     Runnable plans and input files
docs/         Contracts, connectors, recovery and the engineering guide
experiments/  Probes that are not part of the product
scripts/      Repository checks and release packaging
```

## Contributing and license

To contribute, start with [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in [SECURITY.md](SECURITY.md). [Codex instructions](AGENTS.md) are shared with [Claude Code](CLAUDE.md) through a direct import. Edit AGENTS.md to change shared instructions.

[Apache License 2.0](LICENSE). Copyright notice: [NOTICE](NOTICE). Licenses of code compiled into the executable: [third-party notices](THIRD-PARTY-NOTICES.md).

# blood-etl

High-performance ETL in a single binary. No infrastructure required.

**Status: experimental.** There is no release yet. The tagline describes the project goal, not a measured result.

blood-etl is a command line tool that moves and cleans data on one Linux machine. It reads in bounded batches, writes checkpoints as it goes and resumes an interrupted job from the last durable batch. It is written in [Blood](https://github.com/anomalyco/blood).

## What works today

| Area | Support |
| --- | --- |
| [Pipelines](docs/pipelines.md) | CSV and JSONL input and output, column selection, trimming, required fields, reject files, zstd-compressed output |
| [Typed pipelines](docs/typed-pipelines.md) | String, integer, float and boolean casts, casing, defaults, equality filters, JSON or YAML plans |
| [Recovery](docs/recovery.md) | Checkpoints, resume by byte offset, checksums of committed output |
| [Connectors](docs/connectors.md) | SQLite built in, PostgreSQL through `psql`, Parquet through DuckDB, incremental export by id |

## Requirements

- Linux x86-64 (x86-64-v3)
- [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25) and Clang 16 or later to build
- Optional: `psql` for PostgreSQL commands and the DuckDB CLI for Parquet

## Quick start

From a checkout of this repository:

```sh
blood pkg fetch
blood build --release -o blood-etl
binary="$PWD/blood-etl"
work=$(mktemp -d)
cp examples/typed-stores/plan.yaml examples/typed-stores/stores.csv "$work/"
mkdir "$work/out"
cd "$work"
"$binary" run plan.yaml
cat out/part-0.jsonl
```

The last command prints `{"store":"ABC","price":1.25,"active":true}`. The second input row is removed by the filter in [the plan](examples/typed-stores/plan.yaml).

## Commands

| Command | Action |
| --- | --- |
| `validate PLAN` | Check a plan without running it |
| `run PLAN` | Run or resume a pipeline, or a [job that loads a table](docs/unified-pipeline.md) |
| `inspect DIR` | Show the checkpoint of an output directory |
| `run INPUT.jsonl DIR` | Run the [legacy fixed-schema runner](docs/legacy-runner.md) |
| `sqlite-load FILE DB`, `sqlite-export DB DIR` | Transfer to and from SQLite |
| `pg-load FILE TABLE`, `pg-export TABLE DIR` | Transfer to and from PostgreSQL |
| `pg-load-columns FILE TABLE`, `sqlite-load-columns FILE DB TABLE` | Load JSONL into [table columns](docs/connectors.md#table-columns) |
| `parquet FILE DIR` | Convert a JSONL file to Parquet |

Exit codes: 0 success, 1 run failure, 2 invalid usage or plan, 3 completed with rejected rows.

## Limitations

- Inputs must be finite files that do not change during a run.
- One process writes to an output directory on a trusted local filesystem.
- A record is at most 1 MiB.
- Power loss and network filesystems are untested.
- The release executable is dynamically linked against glibc.

## Project layout

```text
src/          Blood sources: core, formats, transforms, config, storage, runner, connectors, cli
tests/        Python integration tests
benchmarks/   Performance scripts
examples/     Runnable plans and input files
docs/         Contracts, connectors, recovery and the engineering guide
experiments/  Probes that are not part of the product
scripts/      Repository checks
```

## Documentation and contributing

The [roadmap](ROADMAP.md) lists what comes next, the [engineering guide](docs/engineering.md) describes the design and the [structure rules](.claude/rules/project-structure.md) say where code goes. To contribute, start with [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in [SECURITY.md](SECURITY.md). Notable changes are listed in the [changelog](CHANGELOG.md).

[Codex instructions](AGENTS.md) are shared with [Claude Code](CLAUDE.md) through a direct import. Edit AGENTS.md to change shared instructions.

## License

[Apache License 2.0](LICENSE). Copyright notice: [NOTICE](NOTICE).

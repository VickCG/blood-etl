# Blood ETL

<img src="docs/images/hero.svg" alt="Stop renting your ETL. One binary, a small server, open source. 20 million rows in 37 seconds on one CPU, 4.88 MiB peak memory, resume by running the same command again." width="100%">

**Move large files into JSONL, SQLite or PostgreSQL with one small executable. Describe the import in YAML. If it stops, run the same command to resume.**

[![CI](https://github.com/VickCG/blood-etl/actions/workflows/ci.yml/badge.svg)](https://github.com/VickCG/blood-etl/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/VickCG/blood-etl?include_prereleases)](https://github.com/VickCG/blood-etl/releases)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

[Install](#install) · [First pipeline](#first-pipeline) · [How it works](#how-blood-etl-works) · [Benchmarks](#performance) · [Recovery](#checkpoints-and-recovery) · [Docs](#documentation)

## Why Blood ETL

- **One executable.** File pipelines and SQLite need no server, no runtime and no compiler.
- **Small memory.** [20 million rows in 37.42 s](#performance) with 4.88 MiB peak RSS on a one-CPU quota.
- **Restarts are safe.** A 2 GiB pipeline [interrupted 30 times](docs/recovery.md#release-v010-alpha1) produced byte-for-byte identical output.
- **Bad rows do not stop the job.** Typed pipelines write them to reject files with a row number and error code, without their content.
- **Fast on CSV.** [Faster than DuckDB 1.4.3](#performance) on three of five measured workloads, by up to 4.7×.
- **Check before you load.** [File delivery](docs/file-exchange.md) reports quality, duplicates and changes for store records, with no network access. Experimental, in the development build.

> [!NOTE]
> Blood ETL is in alpha. Keep your source data and back up checkpoints before upgrading. Plan and checkpoint formats may change. The speed figures come from a development build and the recovery test from alpha.1. [Alpha.2 results](#alpha-2-benchmarks) cover the downloadable release.

## See it in 40 seconds

<img src="docs/images/demo.gif" alt="Silent tour of Blood ETL: file and database sources flow into one executable, data is checked before loading, 20 million rows run with 4.88 MiB peak memory, and three CSV jobs are compared with DuckDB." width="100%">

The clip shows the development build. It charts the three workloads where Blood ETL led; [all five measured workloads](#performance) are listed below.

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

The archive includes a [stores example](examples/typed-stores/plan.yaml). Run it from the unpacked directory.

```sh
cd examples/typed-stores
mkdir out
../../blood-etl validate plan.yaml
../../blood-etl run plan.yaml
cat out/part-0.jsonl
```

The [plan](examples/typed-stores/plan.yaml) keeps three columns, renames `name` to `store`, and gives each column a type. `rules` apply to `columns` in the same order. The last rule keeps only active stores.

```yaml
plan:
  version: 2
  input: stores.csv
  directory: out
  format: csv
  output: jsonl
  columns:
    - {field: name, alias: store, trim: true, required: true}
    - {field: price, alias: price, trim: true, required: true}
    - {field: active, alias: active, trim: true, required: true}
header: true
rules:
  - {kind: string, casing: upper, fallback: null, equals: null}
  - {kind: float, casing: keep, fallback: null, equals: null}
  - {kind: boolean, casing: keep, fallback: null, equals: "true"}
```

Two rows of [CSV](examples/typed-stores/stores.csv) become one typed JSON record.

```csv
active,price,name
true,1.25, abc
false,0,xyz
```

```json
{"store":"ABC","price":1.25,"active":true}
```

**Now run it again.** The first run reports `"rows":2` and `"filtered":1`. The second verifies the committed output, and the file still holds one record.

```sh
../../blood-etl run plan.yaml
../../blood-etl inspect out
```

## How Blood ETL works

<img src="docs/images/data-flow.svg" alt="CSV, JSONL, Word tables and PostgreSQL are built in. PDF, images, JSON and Excel pass through your own extractor, which writes CSV or JSONL. Blood ETL validates, converts, filters, rejects and checkpoints, then writes CSV, JSONL, Parquet, PostgreSQL or SQLite." width="100%">

A YAML plan says which fields to keep, how to convert them and where to send each record. Blood ETL reads CSV and JSONL in bounded batches. It saves the file position only after the output and rejects are durable.

- **PDFs, images and other documents** need an extraction tool of your choice that writes CSV or JSONL. For JSON arrays, write one object per line.
- **Word tables and PostgreSQL** have their own [export commands](docs/connectors.md) that write JSONL.
- **Database loads** [stage JSONL parts](docs/unified-pipeline.md) and commit each part separately.
- **Parquet** is a [separate command](docs/connectors.md) on JSONL.

## What you can do with it

| Job | How Blood ETL handles it |
| --- | --- |
| Load an application database | A [version 3 plan](docs/unified-pipeline.md) transforms a file and upserts rows into SQLite or PostgreSQL. Each part commits separately. Earlier parts remain visible if a later part fails. |
| Cut a wide export down | [Select columns](docs/typed-pipelines.md#selecting-columns-from-a-wider-csv), so names, email addresses and free-text notes stay out of the output. The [orders example](examples/wide-selection/plan.yaml) keeps four of eight. |
| Handle bad records | [Typed pipelines](docs/typed-pipelines.md) write row numbers and error codes to reject files. Exit code `3` tells a worker the job finished with rejects. |
| Add another month of data | [Refresh](docs/refresh.md) verifies the earlier files and output, then transforms only the new files. |
| Track a long-running export | The JSON summary is on stdout. With `--progress`, stderr separates bytes processed from bytes committed. |

Wide CSV selection, preview, progress reporting, monthly refresh and Word table export require a [source build](#build-from-source).

### Transformations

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
| PostgreSQL (tested with 16) | nothing in the development build. Alpha.2 needs `psql` | `pg-load`, `pg-load-columns`, `pg-export` |
| Parquet | DuckDB CLI (tested with 1.4.3) | `parquet` |
| Tables in Word `.docx` files, in the development build | nothing, it is built in | `docx-export` |

Limits and recovery for each are in [connectors](docs/connectors.md).

## Commands

<details>
<summary>All commands. Those marked <b>dev</b> are newer than alpha.2.</summary>

| Command | Action |
| --- | --- |
| `validate PLAN` | Check a plan without running it |
| `preview PLAN` **dev** | Print a bounded sample of the output without writing anything |
| `run PLAN` | Run or resume a pipeline or a job that loads a table. `--progress` **(dev)** reports on standard error |
| `refresh PLAN` **dev** | [Add new monthly files](docs/refresh.md) to an export without redoing the old ones |
| `check PLAN` **dev** | [Compare a job with its PostgreSQL table](docs/unified-pipeline.md#check-before-loading) without loading |
| `verify PLAN` **dev** | [Reconcile loaded rows](docs/unified-pipeline.md#reconcile-after-loading) with the PostgreSQL table |
| `pg-schema TABLE` **dev** | [Show the columns of a PostgreSQL table](docs/connectors.md#inspecting-a-table) |
| `inspect DIR` | Show the checkpoint of an output directory |
| `run INPUT.jsonl DIR` | Run the [legacy fixed-schema runner](docs/legacy-runner.md) |
| `sqlite-load FILE DB`, `sqlite-export DB DIR` | Transfer to and from SQLite |
| `pg-load FILE TABLE`, `pg-export TABLE DIR` | Transfer to and from PostgreSQL |
| `pg-load-columns FILE TABLE`, `sqlite-load-columns FILE DB TABLE` | Load JSONL into [table columns](docs/connectors.md#table-columns) |
| `parquet FILE DIR` | Convert a JSONL file to Parquet |
| `docx-export FILE DIR TABLE` **dev** | [Export a table of a Word document](docs/connectors.md#word-documents) to JSONL |
| `bundle JOB`, `bundle-check JOB`, `bundle-preview JOB ROWS`, `bundle-status DIR` **dev** | [Publish a verifiable delivery of store records](docs/file-exchange.md) with quality, duplicate and change reports. Files only, no database |

</details>

Exit codes: 0 success, 1 run failure, 2 invalid usage or plan, 3 completed with rejected rows.

A backend or an assistant can drive `bundle` over MCP through the separate [TypeScript adapter](mcp/README.md). The executable does not depend on it.

## Checkpoints and recovery

A file pipeline publishes each output part and its rejects durably before it records the input position. After a crash, run the same command again. Resume checks the plan, the source file and the checksum of committed output, and refuses on any mismatch. It never resets or overwrites a directory on its own.

**How much work does a restart repeat?** In a [1.5 million-row CSV test](docs/recovery.md#restart-cost-of-a-column-selection), we stopped the process just before the last of seven parts. On restart, Blood ETL verified the six committed parts and reread only **6 MB of the 811.5 MB input**. The amount of work depends on where the job stops and how much output it must verify.

The alpha.1 build also passed [829 disk-full trials](docs/recovery.md#release-v010-alpha1-1) across eight commands. Each trial checked that committed output survived and that retrying after freeing space produced the expected result.

### Upgrade, back up and roll back

- Finish or discard running jobs before you replace the executable. Checkpoints of one alpha release may not be readable by the next.
- Back up a job by copying its whole output or `state` directory while no run is using it, together with the plan and the input.
- To roll back, run the previous executable against the backup. The first release has no earlier version: keep your source files and delete the output directory to start over.
- A resume needs the same input file. A copy of the input has a new identity and is refused, so restore outputs and rerun into an empty directory when the input was replaced.

## Performance

### Development build · CSV and JSONL

In a [single 4 GB CSV run](experiments/baseline/final-memory-and-connector-probes.txt), Blood ETL processed all 20 million rows and wrote 335 output parts. Peak process RSS was 4,992 KiB (4.88 MiB). RSS excludes the filesystem cache.

For a head-to-head comparison, we ran five synthetic workloads against DuckDB 1.4.3. **All 30 runs matched the expected output.** Each time below is the median of three warm-cache runs. Input sizes are rounded to the nearest MB.

| Workload | Input | Blood ETL | DuckDB |
| --- | ---: | ---: | ---: |
| CSV · select 3 of 100 columns and filter on the middle column | 142 MB | **0.57 s** | 2.68 s |
| CSV · write all fields to JSONL | 200 MB | **0.99 s** | 2.95 s |
| CSV · trim, cast, change case and keep half the rows | 200 MB | **0.94 s** | 2.55 s |
| CSV · keep 1 in 1,000 rows | 183 MB | 0.67 s | 0.77 s |
| JSONL · skip a large escaped string | 233 MB | 2.65 s | **1.05 s** |

Blood ETL was **4.7× faster** on wide CSV. DuckDB was **2.5× faster** on escaped JSONL. The 1-in-1,000 filter was too close to call. On the wide CSV job, peak RSS was **5.25 MiB** for Blood ETL and **90.5 MiB** for DuckDB.

Both tools ran on the same Ubuntu VM with a one-CPU quota, 512 MiB of memory and no swap. Host load varied. Blood ETL synced parts and checkpoints during each run. DuckDB was not asked to sync. See the [run ranges and setup](docs/benchmarks.md#the-build-with-column-selection-2026-12-29) and [raw timings, SQL and memory measurements](experiments/baseline/final-200-warm.json).

### Alpha 2 benchmarks

The [1 GB benchmark](https://github.com/VickCG/blood-etl/actions/runs/52444970690) compared the SIMD build with the previous `dev` build on the same runners. The combined transformation ran **3.0× faster on AMD** and **3.6× faster on Intel**.

| CSV workload | AMD EPYC 9V45 | Intel Xeon 6973P-C |
| --- | ---: | ---: |
| Trim, cast, uppercase and filter → JSONL | **215.1 MB/s** | **214.1 MB/s** |
| Keep half the rows → JSONL | 190.1 MB/s | 188.7 MB/s |
| CSV → CSV | 140.3 MB/s | 138.7 MB/s |
| CSV → JSONL | 113.8 MB/s | 129.5 MB/s |

The [suite](benchmarks/suite_benchmark.py) measured input bytes per second using the median elapsed time of five runs on synthetic data. Both runners used Blood 0.0.25, a one-CPU quota, 512 MiB of memory and no swap. Every output passed its digest check. Peak RSS measures process memory and excludes the filesystem cache.

In a [separate 1 GB comparison](docs/benchmarks.md#baseline-against-duckdb-2026-12-29), alpha.2 finished two CSV workloads **1.4–2.3× faster** than DuckDB 1.4.3 across cold and warm caches. Peak process RSS was about 5 MiB versus 99–125 MiB. These runs used a different host from the GitHub runners above.

## Limitations

- Inputs must be finite files that do not change during a run.
- One process writes to an output directory on a trusted local filesystem.
- A record is at most 1 MiB.
- Power loss and network filesystems are untested.
- The executable is dynamically linked against glibc. There is no macOS, Windows or ARM64 build.
- Rows a version 3 plan already loaded stay when a later row fails.
- v0.1.0-alpha.1 refuses a job once alpha.2 has committed a part over 10 MiB to it.

## Build from source

Blood ETL is written in [Blood](https://github.com/anomalyco/blood). Building it requires [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25) and Clang 16 or later on Linux x86-64.

```sh
blood pkg fetch
blood build --release -o blood-etl
```

On Blood 0.0.25, omitting `--release` produced a byte-identical executable in our Linux build. To benchmark optimization level 3 and full link-time optimization on your workload, build a second executable and run each build with the same input and a fresh output directory.

```sh
blood build --opt 3 --lto full -o blood-etl-lto
```

## Documentation

| Read this | To |
| --- | --- |
| [Quickstart](docs/quickstart.md) | Preview output with the development build before writing files |
| [Typed pipelines](docs/typed-pipelines.md) and [string pipelines](docs/pipelines.md) | Write a plan |
| [Database loads](docs/unified-pipeline.md) | Load, check and reconcile a table |
| [Connectors](docs/connectors.md) | Use SQLite, PostgreSQL, Parquet and Word |
| [File delivery](docs/file-exchange.md) | Verify a delivery before another program loads it |
| [Refresh](docs/refresh.md) | Add monthly files without rebuilding history |
| [Recovery](docs/recovery.md) and [benchmarks](docs/benchmarks.md) | See the evidence |
| [Engineering guide](docs/engineering.md) | Understand the design |

Notable changes are in the [changelog](CHANGELOG.md). Links to files that the release archive does not contain work [on GitHub](https://github.com/VickCG/blood-etl).

```text
src/          Blood sources: core, formats, transforms, config, storage, runner, connectors, cli
tests/        Python integration tests
benchmarks/   Performance scripts
examples/     Runnable plans and input files
docs/         Contracts, connectors, recovery and the engineering guide
experiments/  Raw benchmark and recovery results
scripts/      Repository checks and release packaging
mcp/          Optional MCP server over the command line, a separate TypeScript package
site/         Landing page, a separate Blood package
```

## Contributing and license

To contribute, start with [CONTRIBUTING.md](CONTRIBUTING.md) and the [structure rules](.claude/rules/project-structure.md). Report security problems as described in [SECURITY.md](SECURITY.md).

[Apache License 2.0](LICENSE). Copyright notice: [NOTICE](NOTICE). Licenses of code compiled into the executable: [third-party notices](THIRD-PARTY-NOTICES.md).

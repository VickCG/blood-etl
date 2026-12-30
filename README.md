# Blood ETL

**Stream large files into JSONL, SQLite or PostgreSQL. If an import stops, run the same command to resume.**

[![CI](https://github.com/VickCG/blood-etl/actions/workflows/ci.yml/badge.svg)](https://github.com/VickCG/blood-etl/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/VickCG/blood-etl?include_prereleases)](https://github.com/VickCG/blood-etl/releases)
[![License](https://img.shields.io/badge/license-Apache--2.0-blue)](LICENSE)

Describe the import in YAML and run it from your terminal, a scheduled job or a backend worker. Blood ETL reads CSV and JSONL in bounded batches, converts values, filters rows and records rejected rows separately. File pipelines and SQLite run from one Linux executable.

[Architecture](#how-blood-etl-works) · [Install](#install) · [Try a pipeline](#first-pipeline) · [See the orders example](#from-orders-to-paid-sales) · [Benchmarks](#performance) · [Recovery](#checkpoints-and-recovery)

| What we tested | Result |
| --- | --- |
| [Convert 4 GB of CSV to 5.62 GB of JSONL](#performance) | **20 million rows in 37.42 s** with **4.88 MiB peak RSS** on a one-CPU quota |
| [Select 3 of 100 CSV columns and filter rows](#performance) | **0.57 s** vs **2.68 s** for DuckDB 1.4.3 on 142 MB of warm-cache input |
| [Interrupt a 2 GiB JSONL pipeline 30 times](docs/recovery.md#release-v010-alpha1) | **Byte-for-byte identical output** to the uninterrupted run |

The CSV measurements use a development build. The recovery test used alpha.1. [Alpha.2 results](#alpha-2-benchmarks) cover the downloadable release.

> [!NOTE]
> Blood ETL is in alpha. Keep your source data and back up checkpoints before upgrading. Plan and checkpoint formats may change.

## How Blood ETL works

A YAML plan defines which fields to keep, how to convert them and where to send each record.

```mermaid
flowchart TB
    sources["DATA SOURCES<br/>PDF · CSV · JSON · JSONL · Images · DOCX"]
    sources -->|Prepared CSV or JSONL records| engine
    engine["BLOOD ETL<br/>Extract · Validate · Transform · Load"]
    engine --> files["FILES<br/>CSV · JSONL · Parquet"]
    engine --> db["DATABASES<br/>PostgreSQL · SQLite"]
    engine -.-> reliability["RELIABILITY<br/>Checkpoints · Recovery · Rejects"]

    classDef input fill:#eff6ff,stroke:#2563eb,color:#1e3a8a
    classDef primary fill:#991b1b,stroke:#7f1d1d,color:#ffffff
    classDef target fill:#ecfdf5,stroke:#047857,color:#064e3b
    classDef support fill:#f8fafc,stroke:#64748b,color:#334155
    class sources input
    class engine primary
    class files,db target
    class reliability support
```

**Recovery follows the data.** Blood ETL saves the file position only after the output and rejects are durable. [Database loads](docs/unified-pipeline.md) stage JSONL parts and commit each part separately. [Parquet export](docs/connectors.md) runs as a separate command on JSONL.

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

Try the example included in the alpha.2 archive. The [stores plan](examples/typed-stores/plan.yaml) reads two stores, drops the inactive one, cleans the name and converts text into a number and a boolean.

From the unpacked directory, run the following commands.

```sh
cd examples/typed-stores
mkdir out
../../blood-etl validate plan.yaml
../../blood-etl run plan.yaml
cat out/part-0.jsonl
```

The [input CSV](examples/typed-stores/stores.csv) has two rows.

```csv
active,price,name
true,1.25, abc
false,0,xyz
```

The output has one typed JSON record.

```json
{"store":"ABC","price":1.25,"active":true}
```

**Try running it twice.** The first run reports `"rows":2` and `"filtered":1`. Run the same command again to verify the committed output. The file still contains one record.

```sh
../../blood-etl run plan.yaml
../../blood-etl inspect out
```

## From orders to paid sales

Suppose a store sends an [eight-column export](examples/wide-selection/orders.csv). Your reporting job needs paid orders, country codes and exact decimal totals. Customer names, email addresses and free-text notes can stay out of the output.

The [orders plan](examples/wide-selection/plan.yaml) keeps four fields, renames `order_id`, uppercases country codes and filters on `status`. Three input orders become two JSONL records.

```jsonl
{"order":"1001","country":"NO","total":249.50,"status":"paid"}
{"order":"1003","country":"VN","total":1000.00,"status":"paid"}
```

Use the [development quickstart](docs/quickstart.md) to preview these records before writing files. Wide CSV selection, preview, progress reporting, monthly refresh and Word table extraction require a [source build](#build-from-source) of this branch.

### Put the import to work

| Job | How Blood ETL handles it |
| --- | --- |
| Load an application database | A [version 3 plan](docs/unified-pipeline.md) transforms a file and upserts rows into SQLite or PostgreSQL. Each part commits separately. Earlier parts remain visible if a later part fails. |
| Handle bad records | [Typed pipelines](docs/typed-pipelines.md) write row numbers and error codes to reject files without copying the original values. Exit code `3` tells a worker the job finished with rejects. |
| Add another month of data | [Refresh](docs/refresh.md) verifies immutable files and committed output, then transforms only the new files. It still reads the history to check for changes. |
| Track a long-running export | Capture the JSON summary on stdout. With `--progress`, stderr shows bytes processed and bytes committed so a script can distinguish work in flight from saved progress. |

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

For document imports, extract fields from PDFs, images or Word documents with an external tool and save the records as CSV or JSONL. For JSON arrays, write one object per line.

| Target or source | Needs on PATH | Commands |
| --- | --- | --- |
| CSV and JSONL files | nothing | `run PLAN` |
| SQLite | nothing, it is built in | `sqlite-load`, `sqlite-load-columns`, `sqlite-export` |
| PostgreSQL (tested with 16) | nothing in the development build. Alpha.2 needs `psql` | `pg-load`, `pg-load-columns`, `pg-export` |
| Parquet | DuckDB CLI (tested with 1.4.3) | `parquet` |
| Tables in Word `.docx` files, in the development build | nothing, it is built in | `docx-export` |

A [version 3 plan](docs/unified-pipeline.md) runs one CSV or JSONL file into a PostgreSQL or SQLite table with a single `run` command. Limits and recovery are described in [connectors](docs/connectors.md).

## Commands

The table covers this branch. Commands marked **dev** are newer than alpha.2.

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

Exit codes: 0 success, 1 run failure, 2 invalid usage or plan, 3 completed with rejected rows.

A backend or an assistant can drive `bundle` over MCP through the separate [TypeScript adapter](mcp/README.md). The executable does not depend on it.

## Checkpoints and recovery

**How much work does a restart repeat?** In a [1.5 million-row CSV test](docs/recovery.md#restart-cost-of-a-column-selection), we stopped the process just before the last of seven parts. On restart, Blood ETL verified the six committed parts and reread only **6 MB of the 811.5 MB input**. The amount of work depends on where the job stops and how much output it must verify.

A file pipeline publishes each output part and its rejects durably before it records the input position. After a crash, run the same command again. Resume checks the plan, the source file and the checksum of committed output, and refuses on any mismatch. It never resets or overwrites a directory on its own.

The alpha.1 build also passed [829 disk-full trials](docs/recovery.md#release-v010-alpha1-1) across eight commands. Each trial checked that committed output survived and that retrying after freeing space produced the expected result.

## Upgrade, back up and roll back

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
mcp/          Optional MCP server over the command line, a separate TypeScript package
site/         Landing page, a separate Blood package
```

## Contributing and license

To contribute, start with [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in [SECURITY.md](SECURITY.md).

[Apache License 2.0](LICENSE). Copyright notice: [NOTICE](NOTICE). Licenses of code compiled into the executable: [third-party notices](THIRD-PARTY-NOTICES.md).

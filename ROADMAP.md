# First 90 days

Released on 2026-12-29: `v0.1.0-alpha.1`, a Linux x86-64-v3 executable. It covers next additions 1 to 3 below. Planned for the next alpha: multi-table streams, zstd output and faster record scanning, after they pass the same release qualification.

These milestones are targets. Correctness and reproducible builds take priority over adding connectors.

| Days | Deliverable | Evidence |
| --- | --- | --- |
| 1–7 | Pin a Blood compiler and build a Linux x86-64 prototype | Clean build, bounded JSONL reads, crash experiment, dependency report for YAML, Parquet and PostgreSQL |
| 8–14 | Validate plans and run a JSONL-to-JSONL pipeline | Typed configuration, deterministic transforms, safe diagnostics and reject counts |
| 15–21 | CSV input and restartable output | Quoted newlines, partial batches, concurrent writer refusal and disk exhaustion tests |
| 22–30 | Parquet writer and read-only PostgreSQL snapshot experiment | Independent reader comparison and a measured large-file run |
| 31–45 | Incremental reads for sources with documented publication order | Three runs including an empty interval and an interrupted export |
| 46–60 | Local scheduling and observability | No overlapping writes, bounded retries and a machine-readable run summary |
| 61–75 | Prepare the first release candidate | Reproducible build, offline smoke test, dependency notices and published limitations |
| 76–90 | Evaluate pilot feedback | Record manual interventions, prioritize recurring failures and decide release scope |

## Next additions

Proposed on 2026-12-28, in priority order. Items 1–3 come before the first release candidate.

| Order | Addition | Evidence |
| --- | --- | --- |
| 1 | Load into table columns in PostgreSQL and SQLite. Today `pg-load` writes only `(id, payload jsonb)` | Null, empty and zero stay distinct, a replay changes nothing and a type mismatch commits nothing. Current loads behave as before |
| 2 | Simpler plan format: one entry per column with defaults, and source and destination in one file | One command loads CSV into PostgreSQL, interrupted runs resume safely and existing plan versions still run |
| 3 | Installable release: prebuilt Linux x86-64 binary, short quickstart, CI that builds and tests the Blood code, and `main` updated from `dev` | The quickstart works on a clean machine with the published binary. Runtime dependencies are listed |
| 4 | Speed benchmark against DuckDB and Sling | Same input, hardware and memory limit, with raw results kept. The README claims high performance only if the results support it |
| 5 | `verify` command. First check output parts against the checkpoint, later compare source and destination by key | Edited, truncated and missing parts are detected without changing any file |
| 6 | Run a real workload now instead of waiting for days 76–90, using data the project has permission to use | Failures and manual interventions are recorded. No production data or customer identifiers enter the repository |

Status of item 4 on 2026-12-28: the [first comparison](docs/benchmarks.md) found DuckDB 2 to 5 times faster, so the README makes no performance claim.

Later candidates:

- Range checks on typed columns.
- An option to keep the raw row in reject files, with private access and a retention rule.
- Incremental reads by `updated_at`, after late-data and delete behavior is defined.

## First-party packages

Replace hand-written or external parts with official Blood packages one at a time, after the replacement passes compatibility tests against the current behaviour.

| Area | State | Decision and consequence |
| --- | --- | --- |
| CSV field parsing | Done with pkg/csv | The ETL keeps record boundaries and byte offsets so existing checkpoints stay valid |
| YAML plans | Done with pkg/yaml | The Python converter is removed. Scalars follow YAML 1.2 |
| SQLite | Done with pkg/bsqlite | No sqlite3 client. First load is slower, and some existing schemas are refused. See [connectors](docs/connectors.md#sqlite) |
| PostgreSQL | Next experiment with pkg/pg | Keep psql until authentication, TLS maturity, COPY streaming, retries and ambiguous commits are verified |
| Columnar processing | Benchmark pkg/arrow | Adopt only if it beats row processing on the same workload |
| Parquet writing | Keep the DuckDB CLI | pkg/parquet was found to read only at v0.0.25 |
| Standalone binary | Pending | The release executable is still dynamically linked against glibc |

## Recovery experiment

Use a seeded 2 GiB input on one CPU with 512 MiB of memory and swap disabled. Include legitimate duplicates, malformed rows, long UTF-8 fields and null values. Compare logical output by source position against an independent reference. Repeat with 30 seeded interruptions, including the window after publishing a part and before committing its cursor. Report peak memory, elapsed time, temporary disk and restart overhead.

The initial research targets are a core binary below 50 MB, peak process-tree RSS below 384 MiB and p95 validation startup below 100 ms over 30 runs. Report hardware, toolchain, compression and dataset alongside results. List any native runtime dependencies separately.

Status 2026-12-28: the [first run](docs/recovery.md) recovered from 30 interruptions on 2 GiB of JSONL. The first run found that a kill before the first checkpoint blocked resume, which is now fixed. CSV input is not covered.

Defer global sorting, joins, distributed scheduling, dynamic plugins and hosted management until the local recovery contract is verified.

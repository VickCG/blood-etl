# Changelog

Notable changes to this project.

## Unreleased

### Changed

- blood-etl is built with Blood 0.0.30, and its packages come from that release. Building from source needs that version.

## 0.1.0-alpha.3 - 2026-12-31

### Added

- The `matching` section of a processing policy takes `recovery: candidate-recovery-1`, which also compares records that share a market or alley anchor and a name word. Added pairs always need a person. See [matching](docs/processing-policy.md#matching).
- `bundle JOB` publishes an immutable delivery of store records: candidates, rejects, duplicates, changes against a previous snapshot, review cases, a quality report and a manifest written last. `bundle-check`, `bundle-preview` and `bundle-status` inspect a job without publishing. See [file delivery](docs/file-exchange.md).
- The MCP server runs and verifies version 2 jobs as well as version 1 jobs.
- Experimental: `bundle-export DIR` writes the changes, review cases and rejects of a version 2 delivery as CSV files with their digests. See [CSV exports](docs/processing-policy.md#csv-exports).
- An optional [MCP server](mcp/README.md) runs registered delivery jobs over stdio.
- Experimental: a delivery job of version 2 reads a YAML [processing policy](docs/processing-policy.md) with field mappings, search keys and address lookups against an administrative directory. A policy with `quality` and `comparison` sections makes `bundle` publish a delivery of contract 2.1: changes against an approved baseline, review cases, optional match suggestions, a quality verdict and write intents that stay empty while the period is held. Without those sections only `bundle --development` works and writes a held delivery of contract 2.0.
- The delivery commands block socket creation with a seccomp filter and stop with `E_SANDBOX` where it cannot be installed. See [the decision](docs/engineering.md#decision-the-delivery-commands-cannot-create-sockets).
- `source_columns` reads selected columns from a wider CSV file.
- `docx-export FILE DIR TABLE` writes a table of a Word `.docx` file to JSONL, and refuses tables it cannot read without losing or guessing a value.
- A version 3 job checks its PostgreSQL table before transforming the source and reports every mismatch as `E_SCHEMA`. `check PLAN` runs that check alone.
- `verify PLAN` reconciles the loaded rows of a job with its PostgreSQL table.
- `pg-schema TABLE` prints the columns of a PostgreSQL table as JSON.
- `preview PLAN` prints a bounded sample of output rows and reject codes without writing anything.
- `run PLAN --progress` reports processed and committed bytes on standard error.
- `refresh PLAN` adds new partition files to a published collection without transforming the earlier ones again. Changed, removed, reordered or duplicate partitions are refused.

### Changed

- blood-etl is built with Blood 0.0.28, and its CSV, YAML, SQLite, XML, ZIP and PostgreSQL packages come from that release. Building from source needs that version.
- A failed pipeline prints a `hint:` line after its error code. Exit codes and the first line are unchanged.
- PostgreSQL commands use a built-in client from Blood's `pg` package instead of `psql`. Blood describes its TLS and cryptography as pre-alpha and unaudited. TLS now checks the certificate and host name, MD5 passwords and IPv6 are not supported and connection URIs and service files are not read. See [PostgreSQL](docs/connectors.md#postgresql).
- A failed PostgreSQL command prints the SQLSTATE and the table, column or constraint.
- The check that a column stores a value unchanged converts each row once instead of once per field, which made loads faster.

## 0.1.0-alpha.2 - 2026-12-29

### Added

- A version 3 plan can load several tables with `streams`.
- Pipelines can write zstd-compressed parts with `output` set to `jsonl.zst` or `csv.zst`.

### Changed

- Pipelines parse and write records without copying each field, and publish a part after about 16 MiB of output instead of about 1 MiB. An interrupted run repeats more work than before.
- Records without quotes, escapes or control bytes are located in one SIMD pass.
- A finished part is synced while the next one is filled. An interrupted run can repeat two parts.

### Fixed

- A version 3 plan that failed before staging any row no longer blocks its state directory after it is corrected.

## 0.1.0-alpha.1 - 2026-12-29

First public alpha, released as a Linux x86-64-v3 executable.

### Added

- Streaming JSONL and CSV pipelines with checkpoints and resume.
- Typed casts, filters, defaults and JSON or YAML plans.
- SQLite, PostgreSQL and Parquet connectors, with incremental export by id.
- `pg-load-columns` and `sqlite-load-columns` load JSONL into the columns of an existing table and refuse values the column would change.
- Version 3 plans run from a CSV or JSONL file into a PostgreSQL or SQLite table with one `run` command and resume after an interruption.
- A `decimal` cast keeps every digit, for money columns. Version 3 plans accept it for PostgreSQL targets.
- A release archive with the executable, a runnable example, license notices and SHA-256 checksums, built and qualified by a release workflow.

### Changed

- The license is Apache 2.0 instead of MIT.
- The repository is organized into `src`, `tests`, `docs`, `examples` and `benchmarks`. The Blood package is at the root, so build and test commands run from there.
- Sources are grouped into layers with a checked dependency direction.

### Fixed

- A run killed before its first checkpoint can resume.
- Failed and interrupted exports no longer leave pending files behind.
- `pg-export` no longer publishes a partial file and moves past the missing rows when `psql` loses output and exits 0, for example on a full disk. Export again into a new directory if an earlier build may have done so.

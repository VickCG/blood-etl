# Blood ETL coding checklist

Use this file to execute the [commercial roadmap](commercial-roadmap.md). Start at **01a**. Each checkbox describes one reviewable change or experiment. Checked items have their evidence in the [handoff record](handoff.md), which also names what blocks the open ones. Paths are relative to the repository root. Proposed files and interfaces below are work to implement.

## How to run a task

1. Read [AGENTS.md](../AGENTS.md), the [overview](../README.md), [code rules](../.claude/rules/code-style.md), [layout](../.claude/rules/project-structure.md), [engineering guide](engineering.md) and [CI](../.github/workflows/ci.yml). Inspect the working tree and adjacent tests. Preserve unrelated changes.
2. Pick the first unchecked item with satisfied dependencies. Reproduce any bug and retain its test. Before adding functionality inspect the pinned Blood standard library, then official packages, tests and limits. Record any gaps and pin new resolutions.
3. Implement only the selected change. Run the verification group below. Record evidence, then check the item. If blocked, leave the item open, name the missing prerequisite and continue independent work. Close the parent roadmap item only when its acceptance criteria pass.
4. Use generated data, disposable output and bounded diagnostics. Keep Python in contributor tools. Keep one local Blood executable. Do not publish, tag, deploy, contact users or change licensing as part of this checklist.

## 01 — Remove the unnecessary Sling dependency from comparisons

**First assignment**. Edit [compare_benchmark.py](../benchmarks/compare_benchmark.py), add `tests/compare_benchmark_test.py` and update [benchmarks.md](benchmarks.md). No Blood code changes. The current parser requires three paths, then resolves all three. Environment collection and resume also assume all tools exist.

- [x] **01a** Add a Python unittest that loads the benchmark module without running main. Patch argv, version probes and process calls. Reproduce the parser failure when only Blood and DuckDB are selected and supplied. Keep host cache operations, sudo and systemd out of tests.
- [x] **01b** In `parse_arguments`, derive the ordered selection from repeated `--tool` values or all keys of `COMMANDS`. Validate and resolve only selected paths before generating data. Report missing selected paths through argparse. Reuse the same selection in `main` for rotation and the Sling header copy.
- [x] **01c** In `describe`, keep machine metadata independent of tool metadata. Collect hashes, versions and settings only for selected tools. Preserve historical keys. In `load_report`, check input identity, selected tool identities and compatible settings before accepting old runs. Fail explicitly on incompatibility even under optimized Python. Keep existing reports readable. Prevent stale rows from other selections entering new medians.
- [x] **01d** Exercise the matrix below and check that refused resumes leave the report byte-for-byte unchanged. Test that completed workload/tool/run triples are skipped and missing triples run exactly once.
- [x] **01e** Run `python3 tests/compare_benchmark_test.py`. Add this fast test to contributor CI. Document the verified invocation after a smoke run on a dedicated Linux benchmark VM. Use separate temporary work and report locations. The existing measurement function drops host caches and deletes its attempt directory. Never run it on a shared host.

| Test input | Required observation |
| --- | --- |
| No tool selector, three paths | All three tools rotate as before |
| No selector, no Sling path | Clear usage error before input generation |
| Blood and DuckDB selected, no Sling | No Sling probe, metadata lookup or header copy |
| Blood alone | No DuckDB or Sling subprocess |
| Old compatible three-tool report | Existing measurements remain readable |
| Changed selected identity, seed or input | Resume refuses to combine results |
| Missing selected identity in old report | Actionable refusal without an uncaught key error |

**Smoke run after 01b–d**. Use the release binary at the repository root, GNU time, systemd user scopes, DuckDB on PATH and an isolated Linux VM configured for the existing cache protocol. Run from the root. Inspect the saved report before removing the temporary directory.

```sh
work=$(mktemp -d)
python3 benchmarks/compare_benchmark.py --blood ./blood-etl \
  --duckdb "$(command -v duckdb)" --tool blood --tool duckdb \
  --work "$work" --report "$work/report.json" --size-mib 8 --runs 1
```

Expected result for the default CSV and JSONL workloads is four verified runs. Repeat with the same paths and `--resume`. The run count must stay four. This only tests wiring.

## 02 — Create reusable correctness fixtures

Requires no performance host. Start while 01e is pending if necessary.

- [x] **02a** Inspect `benchmarks/suite_benchmark.py`, `filter_benchmark.py` and `projection_benchmark.py` in the same directory. Generate deterministic CSV columns c000 through c099. Use c000 as a unique row ID, c050 as a flag and c099 as a numeric string. Vary unused values and lengths. Stream generation and expected results without collecting rows.
- [x] **02b** Make 10,000 valid data rows numbered 1 through 10,000. Keep every first, second, hundredth or thousandth row respectively by testing divisibility of the ID. Expect 10,000, 5,000, 100 and 10 emitted rows. Move the flag to the first and last physical positions while preserving header names. Compare ordered values and exact counts.
- [x] **02c** Add a separate malformed fixture and the contract cases in 04a. Keep invalid cases out of speed ratios unless both tools provide equivalent handling. Add JSONL cases with the selected property before and after a large unused escaped string.
- [x] **02d** Verify the independent oracle catches a swapped pair, missing row, duplicate, changed digit and null replaced by an empty string. Feed both engines identical source bytes. Record unsupported cases until the product supports them.

## 03 — Build a baseline and choose one optimization

Requires 01 and 02 for comparisons. Use the [measurement protocol](commercial-roadmap.md) and the existing [benchmark workflow](../.github/workflows/benchmark.yml).

- [x] **03a** Record revision, executable digest, compiler, DuckDB version and query, CPU, disk, OS, quotas, seed, cache state and input/output bytes. Separate alpha.2, current HEAD and candidate measurements. Use equivalent typed schemas, ordering, output and validation.
- [x] **03b** Run the full-output control and mixed job first. Use 100 MB for smoke, 1 GB for the main comparison and a larger input for memory growth. Rotate order over at least five measured repetitions under one CPU, 512 MiB and no swap. Separate cold and warm runs. Record exit, wall time, sync time, peak RSS and verification per run.
- [x] **03c** Profile reading, field location, conversion, encoding, writes and sync separately. Compare storage ceilings with observed bytes per second. Save sanitized raw results in experiments. Document the dominant measured cost and the exact case to repeat after each change.
- [x] **03d** Compute speedup as median DuckDB seconds divided by median Blood seconds on matching verified runs. Report spread, memory, durability differences and failed runs. Repeat noisy tests. Treat 20–50× as a hypothesis. Never substitute a full rebuild for a comparable incremental baseline.

## 04 — Implement explicit wide CSV projection

Requires the 02 fixture. First establish correctness on the general parser. Read [typed contracts](typed-pipelines.md) and [pipeline preparation](../src/runner/pipeline_run.blood).

- [x] **04a** Extend `tests/typed_test.py` with the table below. Separate current compatibility assertions from new opt-in selection cases. Inspect `tests/decimal_test.py` for exact numeric checks.
- [x] **04b** Specify an opt-in full source header list separate from ordered output columns. Check the 16 KiB plan budget. Define validation for duplicates, unknown selections, width mismatch and supported source modes. Document how old readers safely refuse the extension before choosing format versioning. Keep existing strict v2 plans unchanged.
- [x] **04c** Trace `src/config/load.blood`, `rules.blood` and `yaml.blood` in config. Validate JSON and YAML equivalently. Put shared immutable schema data in core. Test invalid settings before opening output. Keep positional CSV, JSONL and database plans compatible.
- [x] **04d** Inspect `index_header`, `resolve_header` and `match_columns` in `src/formats/csv.blood` and `read_order` in `src/runner/pipeline_run.blood`. Validate the complete header once. Map output columns to physical indices once. Check record width against source width. Preserve configured output order and one-based reject column numbering.
- [x] **04e** Verify effective selection and header identity participate in restore checks. Change only selected order, alias or source schema and assert safe refusal without output mutation. Add a runnable example. Run group B and rerun 02 and 03 for wide input.

| Input or action | Expected behavior |
| --- | --- |
| Old strict header with an extra name | Existing refusal remains |
| Declared 100 fields in shuffled order | Three outputs in configured order |
| Duplicate or missing declared name | Fail before publishing output |
| Quoted newline in an unused field | One logical record |
| First predicate false, later integer invalid | Reject at the configured integer column |
| Decimal literal 1.50 compared with 1.5 | Different under encoded equality |
| Empty, missing, null and zero | Preserve the contract for each source type |

## 05 — Reduce decoding and copying

Requires 04 for wide CSV and 03 for performance claims.

- [x] **05a** Trace `locate_fields` and `parse_fields` in `src/formats/csv.blood` through `located_span`, `project_spans` and `typed_csv_record` in `src/transforms/typed_record.blood`. Identify actual copies and repeated scans before modifying the path.
- [x] **05b** Reuse selected field offsets within the current reader buffer. Validate all structure and field counts. Retain the general path for unsupported quoting, escapes and boundary cases. Bound scratch, offsets and encoded expansion by bytes. Never retain a borrow across refill.
- [x] **05c** Compare fast and general paths on equivalent quoted and plain records, UTF-8 splits, CRLF, final unterminated lines and records just below, at and above 1 MiB. Test around the 256 KiB read boundary. Verify rejects cannot leak partial output.
- [x] **05d** Measure JSONL separately through `src/formats/json_fields.blood` and `project_json`. Skip unused decoding only where complete syntax checks and duplicate-key behavior remain identical. Run B and P separately for each parser change.

## 06 — Reduce work for filtered rows

- [x] **06a** Trace `new_typed_stage`, `matches_filter` and `finish_row`. Add tests for multiple predicates, fallback, required empty values, casing, overflow and a failing cast after a mismatch. Verify the original first error wins.
- [x] **06b** Identify output-only work that cannot affect validation. Suppress that work after a mismatch while preserving conversion, error order and comparison semantics. Reuse existing encoded literals. Keep mutable flags local to the row.
- [x] **06c** Alternate emitted, filtered and rejected records across part boundaries. Verify rows equal emitted plus filtered plus rejected, exit 3 on completed rejects, exact reject positions and identical resumed output. Run B, R and P including the 100% control.

## 07 — Select one measured bottleneck at a time

- [x] **07a** If scanning dominates, benchmark one change to `src/formats/scan.blood` against the existing SIMD path. If encoding dominates, remove one measured intermediate in typed processing. If sync dominates, trace `src/runner/part_pipeline.blood` and `part_writer.blood` before experimenting. Record why each unselected path was deferred.
- [x] **07b** Run B and P for each candidate. Run R for writer changes. Drop changes with inconclusive benefit or unexplained regressions. Preserve file and directory sync ordering.
- [x] **07c** Only prototype parallelism after documenting CPU saturation and storage headroom. Budget all in-flight records, completed batches and reorder buffers in bytes. Keep cursor publication on the runner. Test slow first batch, cancellation, worker failure and disk full. Compare equal core counts and ordered output. Record a no-go decision if evidence is insufficient.

## 08 — Verify recovery under real failure boundaries

- [x] **08a** Map sync and rename operations in `src/storage/files.blood`, part writer, manifest and restore. For each boundary add before/after injection cases using existing recovery fixtures. Include output, rejects, directory sync and completion markers.
- [x] **08b** Simulate interruption near the beginning, middle and end, repeated identical rows, sparse output, stale temporary files, missing committed parts, concurrent writers, incompatible state and disk exhaustion. Reacquire the lock and reload durable state after ambiguous failure.
- [x] **08c** Run R. Compare every committed position, count and output byte with uninterrupted execution. Record replay bytes, verification time and any untested boundaries in [recovery.md](recovery.md). Confirm diagnostics contain no row content.

## 09 — Incremental refresh over immutable files

Requires 08. Keep a separate explicit collection mode. Preserve single-file behavior.

- [x] **09a** Document a finite ordered partition list, trusted identity source, bounded index, schema and configuration compatibility. Specify when full content verification is necessary. Record alternatives and crash transitions in the engineering guide before changing durable formats.
- [x] **09b** Implement a pure comparison of prior and candidate partitions. Test no change, append one, duplicate, deletion, reorder, changed history with identical size and timestamp, and changed plan. Refuse ambiguous reuse before writing anything.
- [x] **09c** Stage new partition outputs and rejects, sync them, persist their index, then atomically publish the complete generation. Keep the last completed generation readable through crashes. Reuse the runner for cancellation, retries and commit control.
- [x] **09d** Run B, R and P. Build 100 partitions, add one, rerun unchanged, then mutate history. Compare successful generations with a clean rebuild. Report bytes verified, transformed and written separately. Include equivalent DuckDB incremental work and a separate full-refresh reference.

## 10 — Make the CLI usable without developer tooling

Can start with existing file plans independently of 09.

- [x] **10a** Run the packaged quickstart in a clean temporary directory. Check validate, run, inspect and resume with spaces and Unicode in paths. Record confusing errors, exit codes and stdout before changing behavior.
- [x] **10b** Specify and implement opt-in preview in CLI and runner using production parsing. Bound sample rows, input bytes and displayed bytes. Test no checkpoint, target writes or raw-value logging. Explain incomplete validation when a limit ends sampling.
- [x] **10c** Add opt-in rate-limited stderr progress. Distinguish processed from committed bytes. Test redirected stdout JSON, zero-byte files, cancellation, resume and unknown ETA. Keep old invocations identical.
- [x] **10d** Run B and the packaged walkthrough. Document one successful export, one rejected row, how to correct a bad plan and how to resume safely.

## 11 — Evaluate platform and connector support

- [x] **11a** Inventory compiler targets, glibc, instruction set, native libraries, locking, atomic replacement and directory sync in packaging scripts and CI. Mark Linux x64, Windows x64 and macOS ARM64 verified, blocked or untested with evidence.
- [ ] **11b** Select one feasible target using available demand evidence. Build and test on a native runner. Exercise clean install, Unicode paths, permission denial, file locking, interrupted replacement and recovery before adding release packaging.
- [x] **11c** Evaluate Excel import, native Parquet and PostgreSQL separately against actual user needs. Document library limits, licenses, memory and binary cost. For an implemented connector run shared contracts for empty, single, exact and partial batches, cancellation, cleanup, replay and unsupported capabilities.

## 12 — Validate a desktop workflow

- [x] **12a** Prepare an offline synthetic pilot with import, three-field selection, preview, filter, export, reject inspection, interruption and refresh. Define completion, time, errors and help required. Keep observations empty until actual consented sessions occur.
- [ ] **12b** If observed failures justify a UI, prototype the smallest local interface over the same execution plan and CLI. Test offline use, cancellation, error redaction and restart. Avoid a second engine or independent checkpoint format.
- [x] **12c** Document evidence for paid workflows, scheduling and monitoring separately. Record unmet needs, support costs and unresolved risks. Prepare an internal release checklist covering rollback, privacy, dependency notices, checksums and verified claims. Leave publication and pricing decisions to the owner.

## Verification groups and handoff

| Group | Required evidence |
| --- | --- |
| D | Run `python3 scripts/check_docs.py` and `git diff --check`. Inspect new files separately. |
| B | On supported Linux with Blood 0.0.25 and Clang 16+, run the [roadmap verification commands](commercial-roadmap.md#verification-and-handoff) and all affected CI suites. |
| R | Run first checkpoint, part recovery, refusal and affected upgrade and disk-full tests. Follow the [recovery procedure](recovery.md) on an isolated host. Include boundary coverage and uninterrupted comparison. |
| P | Repeat 03 with the same verified inputs, environment and limits. Link raw evidence and explain regressions. |

Apply D whenever documentation changes and B whenever Blood changes. For Python tooling run the focused tests and applicable CI. Keep unexecuted checks distinct from failures. Include this record in each handoff.

```text
Task ID and status
Files changed
Behavior and compatibility
Commands run and observed results
Skipped checks and exact blockers
Evidence paths and measurement conditions
Remaining risks
Next unblocked task
```

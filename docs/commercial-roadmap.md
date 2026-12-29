# Blood ETL commercial development plan

Build a local tool for an individual who repeatedly turns a large export into a smaller, validated dataset on a laptop. The first end-to-end task is to select three fields from a wide CSV, normalize values, filter rows, export JSONL, inspect rejects and recover after interruption. The second task adds a new monthly file without rebuilding verified history.

Start with **01**. Each numbered item is a work package. Land independently reviewable changes within it. Check a box only after recording evidence in the task handoff. Continue with the next unblocked item. Keep experiments, product changes and release decisions separate. This plan proposes work. It does not authorize publication, deployment, billing or a change of license.

## Starting point and success criteria

- Read the [overview](../README.md), [engineering guide](engineering.md), [typed contract](typed-pipelines.md), [recovery results](recovery.md) and [benchmarks](benchmarks.md). Recheck the working tree against these documents before changing it.
- Alpha.2 reported about 215 MB/s and under 5 MiB process RSS on the 1 GB mixed CSV job with one CPU. The DuckDB comparison used an older build. Do not divide numbers across these runs. A 20–50× win is a research question for named workloads. It is not a release requirement.
- Prioritize exact results, safe restart and predictable memory. Record time to first valid export, time to refresh, peak RSS and bytes read and written. Report failures and unsupported cases. A fast result with different values, error handling or ordering fails acceptance.
- Keep a single Blood executable and the current local file contract for the first milestone. Python is for contributor tooling only. The existing SIMD scanner, precomputed typed column metadata and background file sync are starting points.

## Working agreement for every change

1. Follow [AGENTS.md](../AGENTS.md), [code rules](../.claude/rules/code-style.md) and [layout](../.claude/rules/project-structure.md). Inspect nearby tests, the pinned toolchain and [CI](../.github/workflows/ci.yml). Preserve unrelated edits.
2. Before adding a capability, inspect the pinned standard library and official Blood packages, including code, tests and limits. Record gaps before custom code, FFI or external tools. Pin resolutions, verify licenses and compare correctness, memory and runtime before replacing an implementation.
3. Use synthetic seeded data and disposable directories. Reproduce bugs before fixes. Keep input values, credentials and sensitive paths out of diagnostics and reports. Bound buffers, scratch space, queues and diagnostics in bytes.
4. Keep pure record logic in transforms, parsing in formats, configuration in config, shared types in core and durable operations in storage. The runner controls batches, retries, cancellation and commits. CLI wires adapters. Keep effects and recoverable failures explicit.
5. Preserve CLI exit codes, stdout JSON, public plan and checkpoint behavior. Add compatibility tests and document extensions. Record irreversible choices, alternatives and consequences in the engineering guide.

## Milestone A — Establish a trustworthy baseline

### [x] 01 — Make the existing comparison runnable with Blood and DuckDB alone

1. Inspect [compare_benchmark.py](../benchmarks/compare_benchmark.py). Trace tool selection through argument parsing, executable validation, version collection, command construction and report resume. It currently requires Sling even for two selected tools.
2. Add a contributor test using temporary executables or mocks. Select Blood and DuckDB without Sling installed. Check that an unselected tool is never invoked, a missing selected tool fails clearly and the default three-tool run still validates all three.
3. Resolve only selected executables. Preserve old report readability and selection defaults. Test resume against old and new reports, changed selected binaries and incompatible workloads. Never mix incompatible measurements.
4. Update [reproduction instructions](benchmarks.md) with a verified two-tool invocation and host requirements. Keep cache eviction restricted to a dedicated disposable benchmark host. Do not alter system caches on a shared machine.
5. Run the new tests without privileged operations. On a suitable Linux host smoke-test one small CSV and JSONL run and verify both digests. If the host is missing, report the unverified measurements and continue with fixture work.

**Done when** the two-tool path runs independently, existing three-tool behavior is covered and no production code changed.

### [x] 02 — Build the workload matrix and independent oracle

1. Reuse the generators and verification patterns in [suite](../benchmarks/suite_benchmark.py), [filter](../benchmarks/filter_benchmark.py) and [projection](../benchmarks/projection_benchmark.py). Stream expected output independently of both engines. Give each generated row a stable position.
2. Start with the existing full-output CSV and JSONL cases and the mixed typed job. Add the cases below incrementally. Mark unsupported combinations explicitly until implemented.

| Case | Variables | What it isolates |
| --- | --- | --- |
| Wide CSV | 100 input fields, emit 3 or 100, selected fields first or last | Field extraction |
| Filter | Keep 100%, 50%, 1%, 0.1%, predicate first or last | Work avoided after filtering |
| JSONL | Small selected field beside a large unused value, escaped and plain | Selective decoding |
| Parser boundaries | Quoted newlines, CRLF, split UTF-8, malformed tails, oversized rows | Fallback correctness |
| Recovery | Interrupt early, halfway and near EOF | Verification and replay cost |
| Refresh | 100 immutable partitions, add one, then mutate an old one | Safe reuse and invalidation |

3. Compare ordered values, exact decimal digits, nulls, counts and output sizes. Compare bytes where serialization is identical. Check reject row, code and column against the Blood contract. Keep cases with incompatible semantics out of speed ratios.
4. Test the oracle by intentionally dropping, duplicating and reordering rows and changing a value. Ensure verification fails. Keep generation and verification outside the timed interval.

**Done when** small deterministic fixtures run in contributor tests and every measured case has a reproducible specification.

### [x] 03 — Measure before selecting a hot path

1. Build the baseline and candidate with the same pinned compiler and release flags. Record commit, executable digest, DuckDB version and SQL, OS, CPU model, storage, free space, cache protocol, seed, input bytes and output bytes.
2. Start with 100 MB smoke runs, then 1 GB and a larger input exceeding the memory quota. Use one CPU, 512 MiB and no swap for both. Set DuckDB to one thread and record its internal memory limit. Run multicore tests separately with equal quotas.
3. Alternate tool order over at least five measured runs. Separate warm and cold cache results. Use fresh destinations. Time startup through exit and separately report any additional durability cost. Document checkpoint differences. Never disable production durability to improve a score.
4. Report median, range, input MB/s, rows/s, peak process RSS and available container memory data. Compute speedup as DuckDB median seconds divided by Blood median seconds for the same case. Repeat noisy results. Report a tie or uncertainty when a gain cannot be distinguished from noise.
5. Profile scan, conversion, serialization, write and sync on the slowest representative case. Use available host counters for cycles per input byte, branch misses and allocations. Separate CPU experiments from file-to-file claims. If storage dominates, measure read and durable write ceilings before tuning the parser.
6. Save sanitized raw measurements under experiments and link conclusions from [benchmarks](benchmarks.md). Record missing counters as unavailable.

**Done when** the next optimization has a measured bottleneck, a baseline and a testable hypothesis. Do not claim a win based on a single best run.

## Milestone B — Make wide exports fast and correct

### [x] 04 — Freeze semantics and add explicit CSV selection

1. Trace [typed tests](../tests/typed_test.py), [typed stage](../src/transforms/typed_record.blood), header mapping and [CSV parsing](../src/formats/csv.blood). Capture existing strict header, positional CSV, JSONL and version 3 database behavior before extending the file path.
2. Specify an opt-in selection mode for headered CSV in the typed contract. Decide how to declare the full source schema and ordered output subset. Keep existing v2 strict header matching by default. Check plan size limits with 100 columns. Avoid reusing the database plan version.
3. Write tests for reordered headers, missing or duplicate names, unexpected width, invalid field quoting, duplicate aliases, empty fields, BOM handling and changed mapping on resume. Document which source fields are validated.
4. Implement configuration validation first. Resolve source indices once per header and preserve configured output order. Include the effective selection in compatibility checks. Refuse incompatible state before output mutation.
5. Implement the general parser path first. Compare with the independent wide CSV oracle before optimizing. Add a runnable synthetic example and update integration CI.

**Done when** the 100-to-3 case passes with reordered columns, old plans keep their results and incompatible resumes fail safely.

### [x] 05 — Avoid unnecessary decoding and copies

1. Inspect [record reader](../src/formats/record_reader.blood), [scanner](../src/formats/scan.blood), [JSON fields](../src/formats/json_fields.blood) and [packer](../src/runner/packer.blood). Identify existing borrowed slices, scratch reuse and actual allocations.
2. For simple CSV records, retain offsets and lengths for selected fields while checking the complete record structure and width. Keep borrows inside the read buffer lifetime. Route crossing, quoted or uncertain cases through the proven general path.
3. Trim by adjusting boundaries where equivalent. Reuse batch-local scratch. Stage complete valid rows before exposing bytes to the writer. Check integer arithmetic, escaped output expansion and the 1 MiB input record limit.
4. In a separate change, measure JSONL selection. Skip materializing unused values only where full syntax validation, duplicate-key behavior and missing versus null semantics survive.
5. Differentially test fast and general paths at buffer boundaries and with mixed simple and complex rows. Compare allocations and RSS across input sizes. Retain changes with repeatable benefit and no unexplained control-case regression.

**Done when** the selected fields and rejects agree across paths and measured memory stays bounded as input grows.

### [x] 06 — Filter early without hiding errors

1. Add a failing compatibility test for any observed divergence. Include a false first predicate followed by an invalid cast or required field. The row must still reject with the original column and code.
2. Classify operations at plan time by whether they can fail or affect comparison. Compare after trim, fallback, casts and casing as configured. Preserve exact decimal comparison, including 1.5 versus 1.50.
3. For a known mismatch, skip output-only encoding where safe. Continue required validation in the original error order. Skip additional work only with a proven equivalent result. Avoid a second full row scan.
4. Benchmark all selectivities from 02, including the no-filter control. Compare emitted, filtered and rejected totals and ordered bytes after restart.

**Done when** every row is counted once and a mismatch never hides a rejection. Record which operations were actually avoided.

### [x] 07 — Tune only the measured remaining bottleneck

1. If conversion dominates, fuse adjacent pure operations in the existing typed stage. If scanning dominates, test one scanner change against the current SIMD and general paths. If sync dominates, inspect the existing background sync and publication timeline first.
2. Change one mechanism per experiment. Measure plain and escaped values, short and long records and dense output. Retain a portable fallback. Avoid adding a JIT or new runtime dependency without evidence.
3. Consider workers only after measuring single-core saturation and storage headroom. Prototype bounded batches of complete records with sequence numbers, a byte cap including reordered results and backpressure. Keep publication and cursor advancement on the runner.
4. Inject a slow first batch, worker failure, cancellation and disk exhaustion. Compare ordered output and rejects with one worker. Reject the prototype if it breaks the memory budget or replay contract.

**Done when** results explain which change helped, where it regressed and whether it should ship. A documented decision to drop an experiment is valid.

## Milestone C — Make repeat runs safe for individuals

### [x] 08 — Prove recovery and improve diagnostics

1. Extend [recovery tests](../tests/recovery_test.py) and [part tests](../tests/part_recovery_test.py) to wide projections, mostly filtered input, repeated identical rows and mixed rejects. Vary part boundaries.
2. Inject failures before and after each file sync, rename, directory sync and manifest replacement for output and rejects. Exercise stale temporary files, corrupted state, missing parts, concurrent writers, changed input, full disk and cancellation.
3. Resume and compare with an uninterrupted run by source position, bytes, counts and committed cursor. Verify mismatches leave committed artifacts untouched. Measure verification and replay separately.
4. Ensure each failure has a stable safe code and actionable recovery guidance. Keep row content out of logs. Verify exit 3 for completed typed exports with rejects.

**Done when** no tested interruption loses or duplicates a committed row and users can distinguish retryable failures from incompatible state.

### [x] 09 — Add incremental refresh for immutable monthly files

1. Design a separate opt-in collection contract. Keep single-file resume unchanged. Start with a finite ordered list of immutable partitions. Defer live appends and directory watching.
2. Specify partition identity, ordering, schema, effective plan, destination and state version. Compare full content verification with trusted immutable version identifiers. Never infer unchanged content solely from path, size and timestamp. Count verification I/O in refresh time.
3. Define behavior for additions, duplicates, modifications, deletions, reordering and plan changes. Initially refuse ambiguous changes with a safe explanation and preserve the previous completed generation.
4. Use a bounded on-disk index if history exceeds the memory budget. Commit each partition only after matching output and rejects are durable. Publish the complete generation atomically. Document crash transitions and cleanup ownership before implementation.
5. Test no-op refresh, one new partition, same-size replacement, missing history, interrupted index update and restart. Compare with a complete rebuild. Benchmark equivalent incremental DuckDB processing separately from full refresh.

**Done when** a repeated refresh is idempotent, prior generations survive failed updates and the report states exactly how many bytes were revalidated and transformed.

### [x] 10 — Make the first export self-service

1. Exercise the existing validate, run and inspect commands from a clean unpacked release. Record what a first-time user must know and which errors require reading source.
2. Add a bounded opt-in preview that reuses production parsing and transformations. Specify sample byte and record limits. Do not create output, checkpoints or logs containing raw rows. Keep sample values local and explicitly requested. Explain that sampling cannot validate a full file.
3. Add optional progress on stderr with input bytes, counts and committed progress distinguished from processed progress. Throttle updates. Show an estimate only with sufficient evidence. Keep default stdout JSON and non-interactive behavior stable.
4. Provide a quickstart for selecting columns, fixing a bad plan, finding rejects, interrupting and resuming. Test paths containing spaces and non-ASCII characters, permission denial and insufficient disk space.

**Done when** a clean-machine walkthrough exports a verified file and resumes safely without installing developer tools for the supported file path.

## Milestone D — Validate a commercial desktop product

### [ ] 11 — Test platform feasibility before promising downloads

1. Inventory the pinned compiler, native libraries, Linux-specific locking, sync, rename, CPU features and packaging assumptions. Record supported, blocked and unverified targets separately for Linux x64, Windows x64 and macOS ARM64.
2. Choose the next target using actual pilot demand and toolchain feasibility. Build a minimal file pipeline on a native runner. Test Unicode paths, locking, crash recovery, replacement semantics and CPU fallback before expanding support.
3. Add CI and clean-machine smoke tests for each verified target. Document external requirements for PostgreSQL and Parquet. Evaluate native replacements and Excel import independently using customer demand, official package support and connector contract tests.

**Done when** each advertised platform has reproducible build and recovery evidence. A documented compiler blocker is a feasibility result only.

### [ ] 12 — Validate the desktop workflow and paid value

1. Prepare a local pilot with synthetic data. Ask participants to import, select, filter, preview, export, recover and refresh. Record completion, elapsed time, errors and requests for help with consent. Do not collect customer datasets or enable telemetry by default.
2. Use observed failures to prioritize the next change. Prototype a thin local interface over the existing CLI contracts if users struggle with plans. Keep one engine and one recovery implementation. Test cancellation, malformed input, offline operation and redacted diagnostics.
3. Evaluate saved workflows, scheduling and folder monitoring individually. For automation, define overlap protection, incomplete-file detection, retries and visible failure history before building. Keep pricing, packaging and paid feature boundaries as hypotheses until validated.
4. Prepare a release review covering compatibility, dependency notices, privacy, upgrade and rollback, support instructions, checksums and measured claims. Use the existing release process only on explicit request.

**Done when** the product owner has evidence for the next platform, the workflow users value and the remaining adoption blockers.

## Verification and handoff

Run from the repository root. Use the pinned Blood 0.0.25 and Clang 16 or later on supported Linux x86-64 for Blood changes. Check [CI](../.github/workflows/ci.yml) for additional jobs. These are verification instructions for future changes.

```sh
blood pkg fetch
python3 scripts/check_style.py
python3 scripts/check_layers.py
blood lint
blood test
blood build --release -o blood-etl
python3 tests/pipeline_test.py ./blood-etl
python3 tests/typed_test.py ./blood-etl
python3 tests/decimal_test.py ./blood-etl
python3 tests/first_checkpoint_test.py ./blood-etl
python3 tests/part_recovery_test.py ./blood-etl
python3 tests/refusal_test.py ./blood-etl
```

Run all other affected suites, including connector contracts for connector changes and failure injection for recovery changes. For contributor scripts run their focused tests. For documentation run both checks below and inspect newly created files as well.

```sh
python3 scripts/check_docs.py
git diff --check
```

For each handoff record the task number, changed files, behavior and compatibility, commands and actual results, skipped checks with reasons, raw evidence location, risks and next unblocked task. Report unsupported hosts explicitly. Never mark an unmeasured target as achieved.

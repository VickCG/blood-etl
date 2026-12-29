# Engineering guide for the Blood ETL CLI

Proposed v0.1 design. Target Linux x86-64, one local process, one writer, a finite immutable input and a local output directory. PostgreSQL reads initially use a frozen test snapshot. The first release is the alpha `v0.1.0-alpha.1`.

## 1. Architecture and ownership

Use a modular monolith with a pull-based pipeline. Start with functions and concrete types. Introduce a port when a real adapter or failure-injection test needs substitution. A port describes behavior and can be implemented with Blood services or simple functions.

The [project structure rules](../.claude/rules/project-structure.md) define each source layer, what it owns and which layers it may use. The command line wires adapters to the runner. Core depends on nothing.

### Decision: one package with layered directories

Blood compiles every directory under src into one package and the `etl` namespace. `scripts/check_layers.py` checks the direction of dependencies in CI.

| Alternative | Why not |
| --- | --- |
| One namespace per layer | Every use across layers needs a qualified name, and the compiler still allows either direction |
| A workspace with one package per layer | Adds manifests and public surfaces before any layer is reused on its own |

Consequences: names are unique across the whole product, and the check reads source text, so reviews still cover what it cannot see. Revisit when another program needs one layer without the rest.

### Patterns and limits

- **Pipes and Filters** for ordered transforms. Fuse cheap operations within one pass over a batch. Avoid a queue or full copy between each operation.
- **Ports and Adapters** for external I/O. Model a source cursor as opaque outside its source. Contract sketch: open a snapshot, read a bounded batch with its next cursor, distinguish EOF from error, close.
- **Functional core, imperative shell** for replayable transformations. Inject time and randomness if a feature genuinely needs them. Freeze run-specific values across retries.
- **Explicit state machine** for recovery. Use a typed variant per valid state and exhaustive transitions where the compiler supports them. Keep the transition table testable without a disk.
- **Strategy** for retry classification only when policies differ. Start with a small decision function. Avoid a class hierarchy, service locator, generic repository, event bus, dynamic plugin ABI and distributed coordinator in v0.1.

## 2. Blood code conventions

1. Pin a known working compiler and dependency resolutions. Record the exact build platform. Isolate toolchain upgrades in a separate change with recovery compatibility tests.
2. Follow the [shared Blood conventions](../.claude/rules/code-style.md). Use the formatter from the pinned toolchain when available. Mirror its standard library naming. Default to snake_case for functions and locals, PascalCase for types. Include units such as max_batch_bytes and timeout_ms. Use domain types for offsets, row counts and schema versions where mixing them could corrupt state.
3. Prefer small explicit functions with early error returns. Use Blood's needs and fails declarations for dependencies and expected failures. Use provide at the composition boundary for live or test services. Confirm exact syntax against the pinned compiler.
4. Parse raw settings once. Resolve column names to indices during planning. Keep borrowed data within the reader buffer lifetime. Copy only values that must survive the next read. Check offset arithmetic and allocation sizes.
5. Treat malformed input, permissions, timeouts and full disks as recoverable program errors with actionable diagnostics. Reserve assertions for internal invariants. Never discard a flush, close or synchronization failure.
6. Keep foreign calls in a single adapter per library. Document ownership, lifetime, cleanup, supported platforms, license and binary-size impact. Prefer a tested library over custom database protocols or Parquet codecs.
7. Document invariants and tradeoffs in this guide and behavioral tests. Public contracts document units, null semantics, ownership, failure behavior and replay guarantees. Avoid unrelated formatting changes.

## 3. Execution contract

The runner requests another batch only after resolving the previous commit. A part is published after about 16 MiB of output or 128 MiB of input, and a record is at most 1 MiB. Input and output buffers hold 256 KiB, so memory does not grow with the part. While one part is filled, a second thread syncs the temporary files of the part before it. It renames nothing and moves no cursor: publication and the manifest stay on the main thread, in part order, and publication syncs again before renaming. This trades one more part of repeated work after a kill for less idle time. Publishing from the second thread was rejected because a task cannot take ownership of the output files.

A record with no quote (CSV), backslash or control byte is located in one SIMD pass. Every other record, and the last bytes of a read buffer, take the general reader and parser, which decide all rejections. Budget encoded output, parser scratch, Parquet row groups, rejects and native allocations separately. Bound decompressed sizes. Stop safely if a parser cannot recover record boundaries.

| State | Successful transition | Failure rule |
| --- | --- | --- |
| Validate | Verify plan, lock output, load compatible manifest, pin source identity | No output mutation on incompatibility |
| Read | Produce complete records and tentative next cursor | Reopen at committed cursor on transient errors |
| Transform | Classify each row as emitted, rejected or filtered | Stop if the schema or configured error budget is violated |
| Stage | Write output and reject parts under unique temporary names | Remove only owned temporary artifacts when safe |
| Publish parts | Flush encoders, sync files, rename on same filesystem, sync containing directories | Previous manifest remains authoritative |
| Commit | Write and sync temporary manifest with cursor, counts and part references, atomically replace manifest, sync directory | On ambiguous failure, stop, reacquire lock and re-read durable state before any retry |
| Complete | At EOF verify totals, atomically publish completion marker in manifest | Readers consume completed exports only |

Use deterministic part identity per run and batch. Never append blindly. Keep a bounded manifest using a committed sequence high-water mark and deterministic part paths, or an on-disk index. A file glob cannot establish a commit. Verify referenced parts before resume. A missing committed part fails closed. Ignore orphan parts until verified or regenerated. Keep previous completed exports readable until replacement succeeds.

Resume checks include immutable input identity, effective transform configuration, schema, encoding, destination, state format and compatible engine version. Exclude secrets from persisted configuration. CSV positions end after a complete logical record including quoted newlines. For PostgreSQL, a sequence alone cannot prove commit order. Require a stable snapshot or an explicit publication-order contract. Never promise exactly-once delivery to arbitrary sinks.

Cancellation stops new reads and finishes or aborts the current batch at a safe boundary. Retry only classified transient failures, with bounded attempts, timeout and backoff. No automatic retry of malformed input, unsupported versions, denied access or disk exhaustion. External writes require a separate idempotency contract.

## 4. Acceptance tests

| Change | Required evidence |
| --- | --- |
| Parser | UTF-8 split across buffers, quoted CSV newlines, CRLF, missing values, oversized records, malformed tails and schema drift |
| Transform | Table cases plus generated inputs. Trimming twice equals trimming once. Verify null, missing, empty, zero, overflow and timezone boundaries |
| New connector | Empty source, one row, exact batch boundary, final partial batch, error after a row, cancellation, cleanup, replay and unsupported capabilities |
| Runner | Vary batch sizes. Compare ordered logical values and reject reasons. For one-to-one pipelines read = emitted + rejected + filtered |
| State or writer | Fail before and after every sync and rename. Test disk full, corrupted manifest, changed input, stale temp files, concurrent writer and restart. Verify no missing or additional duplicates by source position, including legitimately identical rows |
| Public interface | Golden tests for config, JSON, stdout/stderr separation, exit codes and prior supported state fixtures. Reject newer unknown state versions without mutation |
| Performance | Fixed input seed and schema, same hardware and compression, cold and warm runs, peak RSS including children, cgroup peak, wall time, throughput and temporary disk. Retain raw results |

A process kill tests process failure. Power-loss claims require separate filesystem or VM fault tests. For release qualification, run 30 seeded interruptions and a 2 GiB input under 512 MiB memory, one CPU and no swap. The Release workflow runs this and the disk-full test on the executable it is about to publish.

## 5. Public interface

Reserve exit 0 for success, 1 for run failure, 2 for invalid invocation or plan, 3 for completion with quarantined rows. Emit one final machine-readable result on stdout for a completed run. Keep progress on stderr. Include a stable error code, stage, safe source alias and record position. Do not include raw rows, DSNs or secret values. Reject files may contain sensitive data and require private access, explicit retention and a documented cleanup path.

Version pipeline schema and checkpoints independently from the CLI release. For incompatible changes document migration, backup and rollback. Never migrate the only state copy in place.

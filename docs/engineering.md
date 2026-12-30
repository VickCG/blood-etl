# Engineering guide for the Blood ETL CLI

Target Linux x86-64, one local process, one writer, a finite immutable input and a local output directory.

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

### Decision: column selection is a separate outer member of the typed plan

`source_columns` sits beside `plan`, `header` and `rules`. It is hashed into the plan identity only when present, so checkpoints of plans without it stay valid.

| Alternative | Why not |
| --- | --- |
| A new plan version | A version also selects the manifest format and job rules, none of which change |
| A new field in `plan` or in every column | Changes the encoding that identifies existing checkpoints |
| Ignore undeclared header names | A renamed or added source column would pass unnoticed |

Consequences: the member cannot be dropped or renamed without refusing its checkpoints, and a source that gains a column needs a plan change and a new output directory.

### Decision: refresh a list of immutable files by content

`refresh` turns a finite, ordered list of partition files into one output generation and reuses the partitions it already published. Single-file `run` and its checkpoints are unchanged.

A collection is a typed plan with `"input": ""` and a fourth outer member, `partitions`, listing 1 to 512 files in order. `directory` holds the state:

```text
directory/
  generation.json        index of the last completed generation, empty before the first one
  partitions/NAME/       one pipeline output directory per partition
```

`generation.json` has a version, the generation number, the plan identity and, per partition, its path, size, BLAKE3 digest, directory, row counts, part count and output checksum, plus a seal over the whole index. It is at most 1 MiB. `NAME` is taken from the content digest and the file identity, so an interrupted refresh finds its own staging directory again.

**Identity.** Every refresh reads every listed file completely and compares its BLAKE3 digest. Path, size and timestamps never prove that a file is unchanged. The bytes read for this are reported.

**Policy.** The new list must start with the published partitions, with the same names, the same content and the same order. Files may only be appended. A removed, renamed, reordered or changed partition, a path or content listed twice and a changed plan are refused before anything is written.

**Order of writes.** The first refresh writes an empty index before it creates anything else, so `partitions/` without an index means the index was lost and is refused. Verify all inputs, then the outputs of reused partitions, then run each new partition with the ordinary runner, and only then replace `generation.json` with a synced temporary file, a rename and a directory sync. Readers follow `generation.json` only.

| Interrupted | State left | The next refresh |
| --- | --- | --- |
| While verifying | Nothing changed | Starts over |
| While a partition is staged | A partial partition directory with its own manifest | Resumes it through the ordinary restore checks |
| After the last partition, before the index is replaced | Complete partition directories | Verifies them and publishes |
| While the index is replaced | A temporary file, or either index after an unconfirmed rename | Reads whichever index is in place |

**Cleanup.** The tool deletes nothing. A partition file that changes while its staging is unfinished leaves a directory that no index references. The owner of `directory` may delete unreferenced directories while no refresh runs.

| Alternative | Why not |
| --- | --- |
| Trust path, size and modification time | A rewritten file can keep all three |
| Require a version identifier from the producer | A local file system supplies none, and a wrong one reuses stale rows |
| Append to the single-file cursor | Changes the existing checkpoint contract and cannot detect changed history |
| One merged output | Appending a partition would rewrite published bytes |
| xxh64 as the content identity | Skipping work depends on it, so it must resist more than accidental damage |

Consequences: a refresh costs a read of all history even when nothing changed. The format of `generation.json` is versioned and newer versions are refused. Modifying or removing history means a new directory. Revisit verification when a source can supply identifiers it guarantees.

### Decision: file delivery is a command of its own with its own contract

`bundle` publishes [a delivery](file-exchange.md) that a separate program verifies before it loads anything. The producer has no database access. It reuses the record reader, the durable writes and the field parsing of the pipelines, and has its own job, checkpoint and manifest.

| Alternative | Why not |
| --- | --- |
| Extend the typed pipeline manifest | A completed pipeline checkpoint is private producer state. Its consumers would have to accept new members, and it cannot describe several streams, comparisons or quality |
| Load the consumer's database from Blood ETL | The consumer owns permissions, review and publication. A second writer would need its credentials and its rules |
| Return records through MCP or another RPC | Records would need a second encoding, limits and recovery. A file can be inspected, rejected, replayed or deleted |
| One JSON array | A reader needs a streaming parser and nothing can be verified or resumed in pieces |
| Keep every key in memory for duplicates and comparison | Memory would grow with the snapshot. An external sort and merge costs temporary disk and stays flat |
| Store a resumable position inside the sort | Sorting and comparing are rebuilt from the committed candidates, which is simpler and has one checkpoint format |

Irreversible once a consumer stores deliveries: contract version 1, the meaning of the classifications and reason codes, UTF-8 JSONL parts with SHA-256, and the manifest published last. Consequences: a delivery costs a second copy of the records plus temporary sort space, the reader must verify before it trusts, and incompatible changes need a new major version.

The MCP adapter is a separate TypeScript package that starts this executable. It was preferred over an MCP server inside the Blood binary so that the engine stays usable alone and follows the official SDK. It holds no record stream, no database access and no publication right.

### Decision: the delivery commands cannot create sockets

`bundle`, `bundle-check`, `bundle-preview` and `bundle-status` install a seccomp filter before they read anything. `socket` and `io_uring_setup` then fail with `EPERM` in the process and in its children. If the filter cannot be installed the command stops with `E_SANDBOX`. The filter is a small C file, `src/cli/deny_network.c`, because the Blood standard library has no sandbox service.

| Alternative | Why not |
| --- | --- |
| Run the producer under `unshare` or `bubblewrap` | Ubuntu 24.04 refuses unprivileged user namespaces by default, so callers would need root or a system policy change |
| `systemd-run` with `RestrictAddressFamilies` | Needs a user service manager, and a caller could no longer signal the producer as its own child |
| Leave isolation to each caller | The direct command line and the adapter would each need a launcher, and a caller could forget it |

Consequences: Linux on x86-64 or ARM64 only, which matches the supported platforms. An environment that forbids seccomp cannot run the delivery commands. The filter guards against an accidental or injected connection by this executable. It is not a boundary against a replaced executable, so callers still verify the engine digest and give it a minimal environment. Other commands, including the database connectors, are not filtered.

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

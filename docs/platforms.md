# Platform and connector feasibility

An inventory, not a promise. Only Linux x86-64 is supported. Evidence was gathered on 2026-12-29 with Blood 0.0.25.

## Targets

| Target | Status | Evidence |
| --- | --- | --- |
| Linux x86-64 | Verified | CI builds and tests on Ubuntu 24.04. The release workflow also runs recovery, disk-full and a clean-system smoke test |
| Linux ARM64 | Untested | Blood publishes `blood-0.0.25-linux-arm64.tar.gz`. No build or run of blood-etl on ARM64 hardware |
| macOS ARM64 | Untested | Blood publishes `blood-0.0.25-macos-arm64.tar.gz`. No build or run of blood-etl on macOS |
| Windows x64 | Untested | Blood publishes `blood-0.0.25-windows-x86_64.zip`. No build or run of blood-etl on Windows |

The [pinned release](https://github.com/anomalyco/blood/releases/tag/v0.0.25) and `blood build --target` show that the compiler targets these systems. That does not show that this program builds or behaves correctly there.

## What the program assumes

| Assumption | Where | What a new target must prove |
| --- | --- | --- |
| x86-64-v3 CPU | The release executable. Record scanning uses 32-byte vectors | A build for the baseline CPU runs and passes the scanner tests |
| glibc 2.38 or later | `objdump -T` of the release build. It links only `libc` and `libm` | The oldest supported system library |
| Exclusive lock on the output directory | `std.sys.Fs.lock` in the runner and connectors | A second writer is refused, also after a crash |
| Atomic replace by rename | Output parts, manifest, watermark and `generation.json` | Replacing an existing file is atomic, also while a reader holds it |
| Directory sync | After every publication | A supported call, or a documented weaker guarantee |
| File identity from device, inode, length and change time | Resume checks | A stable equivalent that changes when content is replaced |
| `ReadNonBlockNoFollow` opens | Input and staged files | Symbolic links and special files are refused |
| Modes 0700 and 0666 | State directories and output parts | Access control with the same privacy |
| `psql` and `duckdb` on `PATH` | PostgreSQL and Parquet commands | The client exists and behaves the same, including exit codes on failed writes |
| `strace`, loop mounts, systemd scopes | Fault injection and resource limits in tests | Another way to interrupt at durable boundaries |

## Choosing the next target

No user or pilot has asked for another platform, and no native runner for one is available to this work: the development machine is an Intel Mac that runs Linux in virtual machines. Porting is therefore not started. It needs both:

- Demand: pilot participants or users who name a platform. See [the pilot](pilot.md).
- A native runner: for example a hosted `ubuntu-24.04-arm`, `macos-14` or `windows-2025` runner, which needs a pushed branch and the owner's approval.

The first change on such a runner is a file pipeline only, followed by Unicode paths, permission denial, locking, interrupted replacement and recovery, before any packaging.

## Connector candidates

No user need has been recorded for any of them. The package facts come from the READMEs and file listings of the official packages at tag v0.0.25, all Apache-2.0 as part of the Blood repository. None is a dependency of blood-etl.

For cost, each was built into a minimal release program on Ubuntu 24.04 x86-64 and run once on synthetic data. The baseline program only reads a file and is 232 KB. All four link only `libc`. [Raw output](../experiments/baseline/final-memory-and-connector-probes.txt).

| Probe | Binary | What it did | Peak RSS |
| --- | --- | --- | --- |
| Parquet reader | 584 KB, 352 KB over the baseline | Read the footer and the statistics of one integer column of a 0.8 MB file with 200,000 rows | 4 MiB |
| zip and xml | 445 KB, 213 KB over | Scanned one worksheet of a 2.3 MB workbook with 200,000 rows, without interpreting cells | 121 MiB |
| PostgreSQL client | 1.8 MB, 1.6 MB over | Fetched 200,000 rows of about 200 bytes with `simple_query`, which collects the result, over a local connection without TLS | 78 MiB |

The Parquet probe does not decode values, so it says nothing about reading data. The workbook and PostgreSQL figures grow with input, unlike the current pipeline.

| Candidate | What exists | Limits to resolve | Position |
| --- | --- | --- | --- |
| Excel import | `pkg/zip` reads containers, `pkg/xml` scans incrementally. No spreadsheet package | `zip` takes the whole archive in memory. Shared strings, styles, dates and formulas would be our code, and a workbook has no byte offset to resume from | Defer until a user cannot export CSV |
| Native Parquet | `pkg/parquet` is an alpha reader over a whole file in memory | It writes nothing, and the `parquet` command writes Parquet. Reading would need bounded access by row group | Keep the DuckDB CLI |
| Native PostgreSQL | `pkg/pg` speaks the wire protocol with `COPY` in and out | Its README says Blood's TLS and cryptography are pre-alpha and unaudited, and not for production. It connects over IPv4 only | Keep `psql` for authentication and transport |

A connector that gets implemented must pass the shared contracts in [the engineering guide](engineering.md#4-acceptance-tests): empty, single, exact and partial batches, cancellation, cleanup, replay and unsupported capabilities.

# Recovery experiment

[recovery_test.py](../tests/recovery_test.py) kills a typed JSONL run 30 times, resumes it and compares the result with an uninterrupted run and with expected rows computed independently in [recovery_data.py](../tests/recovery_data.py).

## Run

Linux with systemd user scopes, strace, GNU time, Python 3.11 or later and free disk of about 1.3 times the input size. From the repository root, with a release build:

```sh
python3 tests/recovery_test.py /path/to/blood-etl --work /path/to/scratch --report report.json
```

Use --size-mib for a shorter rehearsal. Every attempt runs with one CPU, 512 MiB of memory and swap disabled.

## Method

- A seeded source with identical repeated rows, malformed and non-object lines, null, empty and missing values, failed casts, filtered rows, CRLF endings and UTF-8 fields up to 60,000 characters.
- 16 kills injected by strace on entry to a system call: at the part rename, the reject rename, the manifest rename and the directory sync that follows it, four of each. The state on disk is asserted for each.
- 10 kills after a seeded number of new parts and 4 after a seeded delay below 0.4 s.
- After the last resume, the manifest and every part and reject file must match the uninterrupted run byte for byte. Each output row must match the expected value at its source position.

## Result, 2026-12-28

Commit d90b471 with the first-checkpoint fix described below, Blood 0.0.25 release build, Ubuntu 24.04 x86-64 virtual machine, kernel 6.8.0-155, 2 vCPUs, seed 20261228. The [raw report](../experiments/recovery/2gib-seed-20261228.json) holds every attempt.

All 30 interruptions recovered and the output matched. The first-checkpoint case also recovered.

| Measure | Value |
| --- | --- |
| Input | 2,147,483,688 bytes, 506,094 rows |
| Rows emitted, rejected, filtered | 459,033, 32,128, 14,933 |
| Parts | 337, the last kill left 298 committed |
| Uninterrupted run | 50.3 s here, 31.8 s in an earlier run of the same experiment |
| All 31 attempts together | 85.7 s |
| Process start to first new commit, attempts without strace | minimum 0.12 s, median 0.24 s, maximum 0.45 s |
| Peak process RSS, uninterrupted and final run | 6,656 KiB |
| Output directory at end | 358,356,081 bytes, including 12 leftover temporary files |

The combined attempt time includes work redone after each kill and strace overhead on 16 attempts, so it is not a clean measure of restart cost. Elapsed times vary widely on this VM. A restart reads every committed part again before continuing.

## Release v0.1.0-alpha.1

Run on 2026-12-29 on the candidate built from the release branch, Blood 0.0.25 release build, on a new Ubuntu 24.04 x86-64 virtual machine with kernel 6.8.0-155 and 2 vCPUs, seed 20261228. Binary SHA-256 `fcfc606f2bce5cd0f8483eee08fa4546951a4ab61ab7d1f39353081f8f3921d2`. The [raw report](../experiments/recovery/v0.1.0-alpha.1-recovery.json) holds every attempt.

All 30 interruptions recovered and every output file matched the uninterrupted run and the independent reference. The first-checkpoint case also recovered.

| Measure | Value |
| --- | --- |
| Input | 2,147,483,688 bytes, 506,094 rows |
| Rows emitted, rejected, filtered | 459,033, 32,128, 14,933 |
| Parts | 337, the last kill left 300 committed |
| Uninterrupted run | 30.7 s |
| Process start to first new commit, attempts without strace | minimum 0.11 s, median 0.15 s, maximum 0.23 s |
| Peak process RSS | 6,912 KiB |
| Output directory at its largest | 322,271,777 bytes |

The Release workflow repeats this test and the disk-full test on the executable it publishes and records the results, with that executable's SHA-256, as annotations on the run.

## Release v0.1.0-alpha.2 candidate

Run on 2026-12-29 by the [Release workflow](https://github.com/VickCG/blood-etl/actions/runs/52467657348) on commit cddc2bf, Blood 0.0.25 release build, on a GitHub-hosted Ubuntu 24.04 x86-64 runner, seed 20261228. Binary SHA-256 `f0dc68b86c8df69f0c1eb7a091af3e60b6f5e19f5adfe80fdf9bac555d6daee0`.

All 30 interruptions recovered and every output file matched the uninterrupted run and the independent reference. The first-checkpoint case also recovered.

| Measure | Value |
| --- | --- |
| Input | 2 GiB of JSONL |
| Parts | 22, the last kill left 18 committed |
| Uninterrupted run | 1.46 s |
| Process start to first new commit, attempts without strace | minimum 0.15 s, median 0.18 s, maximum 0.56 s |
| Peak process RSS | 6,820 KiB |
| Output directory at its largest | 922,601,772 bytes |
| Temporary files left after 30 kills | 97 |

Parts are now about 16 MiB, and a killed run can leave the temporary files of two of them. Alpha.1 reached 322,271,777 bytes on the same test. The two runs used different machines, so their times are not comparable.

The same workflow ran [part_recovery_test.py](../tests/part_recovery_test.py), which kills or fails a three-part run at every fsync and rename for each output format, and [upgrade_test.py](../tests/upgrade_test.py), which resumes jobs that alpha.1 left unfinished.

## Fixed: first checkpoint

The first run of this experiment, on commit d90b471, found that a run killed before its first manifest was renamed into place could not resume. The temporary file made the directory look used, so every later run exited 1. The legacy runner, configured pipelines and connector export shared the rule. All three now treat a directory holding only temporary files of their own state file as new. [first_checkpoint_test.py](../tests/first_checkpoint_test.py) failed for all three before the change and passes after it.

## Disk full

[disk_full_test.py](../tests/disk_full_test.py) runs legacy, pipeline, sqlite-export, sqlite-load, parquet and pg-export out of space, then gives the space back. A trial passes when committed output stays intact, success is never reported with wrong output and the same command then produces the reference result.

It needs strace, passwordless sudo for a loop mount, mkfs.ext4, DuckDB and PyArrow. pg-export is skipped without PostgreSQL server tools. From the repository root:

```sh
python3 tests/disk_full_test.py /path/to/blood-etl --report report.json
```

- Injected: strace returns ENOSPC from one openat, write, pwrite64, fsync, fdatasync or renameat at a time. Every call up to the hundredth, then every tenth.
- Real: a 64 MiB ext4 volume with 0 KiB to 16 MiB left free.

Result on 2026-12-28, commit 83a02b4 with the pg-export fix below, on the same VM, [raw report](../experiments/recovery/disk-full.json). No trial was broken.

| Command | Injected trials | Full-volume trials | Broken |
| --- | --- | --- | --- |
| legacy | 77 | 16 | 0 |
| pipeline | 78 | 16 | 0 |
| sqlite-export | 77 | 16 | 0 |
| sqlite-load | 31 | 16 | 0 |
| parquet | 36 | 16 | 0 |
| pg-export | 259 | 16 | 0 |

A failed Parquet conversion leaves its temporary file. Retrying does not need it removed, but it uses space.

### Release v0.1.0-alpha.1

The same test ran on 2026-12-29 on the executable described under [the release run](#release-v010-alpha1), with PostgreSQL 16 present. No trial was broken. [Raw report](../experiments/recovery/v0.1.0-alpha.1-disk-full.json).

| Command | Injected trials | Full-volume trials | Broken |
| --- | --- | --- | --- |
| legacy | 73 | 16 | 0 |
| pipeline | 74 | 16 | 0 |
| sqlite-export | 73 | 16 | 0 |
| sqlite-load | 27 | 16 | 0 |
| sqlite-load-columns | 28 | 16 | 0 |
| sqlite-job | 166 | 16 | 0 |
| parquet | 28 | 16 | 0 |
| pg-export | 232 | 16 | 0 |

### Release v0.1.0-alpha.2 candidate

The [same workflow run](https://github.com/VickCG/blood-etl/actions/runs/52467657348) repeated the test with two cases added: a three-part pipeline with plain and with zstd output, so that a part is synced while the next one is filled. No trial was broken.

| Command | Injected trials | Full-volume trials | Broken |
| --- | --- | --- | --- |
| legacy | 73 | 16 | 0 |
| pipeline | 50 | 16 | 0 |
| multi-part | 179 | 10 | 0 |
| multi-part, zstd | 179 | 10 | 0 |
| sqlite-export | 73 | 16 | 0 |
| sqlite-load | 27 | 16 | 0 |
| sqlite-load-columns | 28 | 16 | 0 |
| sqlite-job | 86 | 16 | 0 |
| parquet | 28 | 16 | 0 |
| pg-export | 233 | 16 | 0 |

### Fixed: pg-export lost rows

The first run of this test, on commit c9a8c22, broke 7 pg-export trials. psql exits 0 after a write to its output fails. It stops fetching at the end of the current 64-row batch, so the pending file could have a gap followed by more rows. The export checked only that ids increased, published the file and moved the watermark past the gap. In a reproduction with 3,000 rows and one failed write, the run reported success with 123 rows and the following run brought the total to 2,995.

The export now asks PostgreSQL, in the same snapshot, for the row count and byte length of the delta and publishes nothing unless the received file matches both. [connector_test.py](../tests/connector_test.py) drops a row, and separately two bytes inside a row, from the output of a psql that still exits 0. It failed before the change and passes after it. Later builds replaced `psql` with a built-in client, and [postgres_client_test.py](../tests/postgres_client_test.py) cuts its connection in the middle of an export instead.

A directory exported by an earlier build during a full or failing disk may already miss rows. Export it again into a new directory.

## Column selection and refresh, 2026-12-29

Run on the release build with [column selection](typed-pipelines.md#selecting-columns-from-a-wider-csv) and [refresh](refresh.md), executable SHA-256 `61e2a7ddf1cde6257aa77b565b338d7bffbbaa4dc3218c845b753f86422a7573`, on Ubuntu 24.04 x86-64 virtual machines.

### Commit boundaries

| Step, in order | State if interrupted here |
| --- | --- |
| Create the first manifest: temporary file, sync, rename, directory sync | Empty directory, or a temporary file that the next run ignores |
| Write the part and its rejects to temporary files | Temporary files only, cursor unchanged |
| Sync both temporary files on a background thread | The same |
| Sync and rename the part, sync the directory | A part that no manifest lists. It is written again |
| Sync and rename the rejects, sync the directory | Part and rejects that no manifest lists. Both are written again |
| Replace the manifest: temporary file, sync, rename, directory sync | The old or the new manifest, never a partial one |
| Exit after the completion marker | Complete. A rerun changes nothing |
| Refresh: write an empty index before the first partition | No index and an empty directory, or an empty index |
| Refresh: run each new partition | The previous index stays; an unfinished partition resumes like a run |
| Refresh: replace `generation.json` | The old or the new generation |

### What was exercised

| Test | Interruptions | Result |
| --- | --- | --- |
| [projection_recovery_test.py](../tests/projection_recovery_test.py): filtered selection with rejects, 4 parts, `jsonl` and `jsonl.zst` | Per format, a kill at each of 28 `fsync` and 14 `renameat` calls, an `EIO` at each of them, a kill after completion, `ENOSPC`, kills early, halfway and before the last part, stale temporary files | Every resume matched the uninterrupted run |
| The same test, refusals | Missing and shortened committed files, a second writer, a changed selection and a changed filter | Refused with exit 1, directory unchanged, no row content on standard error |
| [refresh_test.py](../tests/refresh_test.py) | Kills and errors at every `fsync` and `renameat` of an append, sampled `ENOSPC` from `write` and `openat`, kills during the first refresh, damaged, newer and lost index | A readable generation at every point, and the same result after rerun |
| [disk_full_test.py](../tests/disk_full_test.py) with the added `selection` and `refresh` cases, PostgreSQL 16 present | Injected `ENOSPC` and a full 64 MiB volume | No trial broken, [report](../experiments/recovery/2026-12-29-selection-refresh-disk-full.json) |
| [recovery_test.py](../tests/recovery_test.py), 2 GiB typed JSONL | 30 kills | Matched the uninterrupted run and the independent reference, [report](../experiments/recovery/2026-12-29-selection-refresh-recovery.json). Uninterrupted 6.0 s, restart to first new commit 0.48–0.86 s, peak RSS 6,272 KiB |

[part_recovery_test.py](../tests/part_recovery_test.py), [first_checkpoint_test.py](../tests/first_checkpoint_test.py), [refusal_test.py](../tests/refusal_test.py) and [upgrade_test.py](../tests/upgrade_test.py) with `v0.1.0-alpha.1` passed on the same executable.

### Restart cost of a column selection

3 of 100 CSV columns, keeping half the rows: 1,500,000 rows, 811,507,192 input bytes, 38,735,726 output bytes, 7 parts, on one of the machines above without resource limits. A part closes after 128 MiB of input here, which bounds the replay. Median of three kills at each point, [raw result](../experiments/recovery/2026-12-29-selection-replay.json).

| Killed | Committed parts | Input read again | Time to finish |
| --- | --- | --- | --- |
| Not killed | 0 | all | 3.36 s |
| After the first part | 1 | 677 MB | 1.43 s |
| Halfway | 3 | 409 MB | 1.24 s |
| Before the last part | 6 | 6 MB | 0.05 s |

The times are smaller than the uninterrupted run scaled by the input left, because a restarted run reads cached input. Checking a complete run, which reads every committed byte, took 0.013 s. Verification grows with committed output, so it costs more when the output is as large as the input.

## File delivery, 2026-12-29

Run on a release build with [file delivery](file-exchange.md), on an Ubuntu 24.04 x86-64 virtual machine.

| Step, in order | State if interrupted here |
| --- | --- |
| Write the first checkpoint | No delivery file. A temporary file in `producer-state` at most |
| Seal a candidate or rejected part, then replace the checkpoint | A part the checkpoint does not name. It is removed and written again |
| Rebuild the sort and write duplicate, change and review parts | All of them are removed and rebuilt |
| Write `quality.json`, `summary.json` and `parts.jsonl` | No manifest, so no delivery. They and their temporaries are replaced or removed |
| Publish `manifest.json` | No manifest or a complete delivery |

[delivery_recovery_test.py](../tests/delivery_recovery_test.py) publishes 3,202 rows with rejects, duplicates and a baseline, in several parts. It kills the process at every `fsync` and `renameat`, fails each of them with `EIO` and samples `ENOSPC` from `openat` and `write`. After each of the 187 interruptions either no manifest existed or the delivery matched the uninterrupted one, and the rerun produced the same bytes. The first run of this test found a metadata temporary that a resume left in `delivery`, where a reader would refuse it. It is now removed. Power loss is not covered.

## Not covered

- Power loss and network filesystems. A process kill does not show that data survives a power cut.
- Kills around quoted multi-line CSV records.
- Interruptions of the legacy two-path runner and of connector exports after their first checkpoint.
- More than one seed, or memory including filesystem cache.
- Full-width output. The plan drops a padding column so the run fits the test disk.

Leftover temporary files from killed runs are never removed.

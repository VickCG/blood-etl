# Speed comparison with DuckDB and Sling

Measured on 2026-12-28 on a build of commit 58efbc2, which is older than `v0.1.0-alpha.1`. The released executable was not measured again. blood-etl was slower than DuckDB in every case, by 2 to 5 times, and used less than a tenth of its memory. Every counted run produced the expected rows. These results do not support calling blood-etl high performance.

A [later baseline on a different workload](#baseline-against-duckdb-2026-12-29) measured commit 563742d 1.4 to 2.3 times faster than DuckDB. Neither result carries over to the other workload.

## Results

Wall time in seconds, median of three runs with the fastest and slowest in parentheses.

| Input | blood-etl | DuckDB | Sling |
| --- | --- | --- | --- |
| JSONL, 512 MiB | 20.6 (19.8–23.2) | 6.4 (6.0–6.8) | 213 (211–388) |
| CSV, 2,244,357 rows | 23.6 (23.3–27.4) | 11.3 (7.0–16.9) | 230 (173–240) |
| JSONL, 2 GiB | 161 (108–167) | 34.7 (33.4–53.6) | not run |
| CSV, 8,977,353 rows | 171 (145–180) | 42.5 (38.3–46.7) | not run |

Each CSV input holds the same rows as the JSONL input above it, in about 15% fewer bytes. Sling was not run at the larger size. From its rate at the smaller one, a single run would take about 15 minutes.

| | blood-etl | DuckDB | Sling |
| --- | --- | --- | --- |
| Peak process memory | about 5 MiB | 67–95 MiB | 144–154 MiB |

Peak memory is the largest resident set of one process, as GNU time reports it. It excludes the page cache.

## Setup

- An Ubuntu 24.04 virtual machine with 2 vCPUs, 4 GB of memory and kernel 6.8.0, on a host that was not idle.
- Each run in a systemd scope with one CPU, 512 MiB of memory and no swap. The page cache was dropped before every run, and the tool order rotated each round.
- blood-etl built from commit 58efbc2 with Blood 0.0.25.
- DuckDB 1.4.3 with `threads=1` and `memory_limit=384MB`.
- Sling 1.6.10 with `GOMAXPROCS=1` and telemetry disabled.

The input is synthetic and seeded. Each row has five string fields. The job reads every field, trims one and writes JSONL, so the output is almost as large as the input. The benchmark compares every output row with a digest computed while generating the input.

Sling needed two adjustments. It flattens JSONL input only with `flatten` set, and it reads a copy of the CSV with a header line added so it can name the columns.

## Reading the numbers

- blood-etl makes each output part and checkpoint durable as it goes, about every 1 MiB. The other tools were not asked to. The reports also record the time of a `sync` after each run. Adding it raises DuckDB's medians by at most 1.1 s, and blood-etl remains 2 to 4.5 times slower.
- Sling's result describes a local file to local file job. In a 20,000-row probe it made about one write call per output row. Nothing here measures its database transfers.
- Times varied widely between runs, by up to 2.4 times between the fastest and slowest of one case. The host was not idle. Treat small differences as noise.
- One Sling run of 1,635 s is excluded because the host was suspended during it. It was repeated, and the report keeps it under `excluded` with the reason.
- These numbers predate the changes measured in the workload suite below.

Not covered: other data types, wide or deeply nested rows, more than one CPU, database sources, and the cost of resuming after an interruption. [Recovery](recovery.md) covers correctness after interruptions.

Raw results: [512 MiB](../experiments/benchmark/compare-512mib.json), [2 GiB JSONL](../experiments/benchmark/compare-2gib-jsonl.json) and [2 GiB CSV](../experiments/benchmark/compare-2gib-csv.json).

## Reproduce

Use a disposable Linux machine that runs nothing else: before every run the script drops the page cache of the whole machine, and it deletes its `attempt` directory under `--work`. It needs systemd user scopes, GNU time, passwordless sudo and the tools you select. Allow free disk space of about three times the JSONL input size.

Choose tools with repeated `--tool`. Without it, all three are measured. Only the paths of selected tools are needed. From the repository root, with Blood and DuckDB:

```sh
work=$(mktemp -d)
python3 benchmarks/compare_benchmark.py --blood ./blood-etl --duckdb "$(command -v duckdb)" \
    --tool blood --tool duckdb --work "$work" --report report-512.json --size-mib 512 --runs 3
```

Add `--sling "$(command -v sling)"` and drop both `--tool` options to include Sling. The 2 GiB runs above used `--size-mib 2048 --tool blood --tool duckdb`, with `--workload csv` and another report file for the CSV case. Keep the report outside the work directory. The generated input stays in the work directory.

`--resume` keeps the runs already in the report and measures the rest. It refuses, and leaves the report as it was, when the input, a selected tool, its settings or the machine differ from what the report records. The summary covers the selected tools only.

This invocation with `--size-mib 8 --runs 1` was run on 2026-12-29 in a new Ubuntu 24.04 virtual machine without Sling, with DuckDB 1.4.3 and a build of commit 563742d: four runs matched, and repeating it with `--resume` added none. It checks the wiring, not speed.

## Workload suite, 2026-12-29

[The suite](../benchmarks/suite_benchmark.py) generates rows of about 200 CSV bytes with eight columns, runs each workload under one CPU, 512 MiB and no swap with the page cache dropped, and compares a digest of every output byte. 100 MB of CSV input (the JSONL case holds the same rows), median of five runs, same virtual machine as above with 4 GB and Blood 0.0.25. Before is the tree without the SIMD pass, after is with it. Neither includes the background sync.

| Workload | Before, MB/s | After, MB/s |
| --- | --- | --- |
| CSV to CSV | 147 | 175 |
| CSV to JSONL | 130 | 152 |
| JSONL to JSONL | 165 | 171 |
| CSV, keep half, to JSONL | 164 | 196 |
| CSV, trim two columns, to JSONL | 135 | 145 |
| CSV, cast three columns, to JSONL | 128 | 139 |
| CSV, trim, cast, upper case and filter, to JSONL | 154 | 170 |
| CSV read, nothing emitted | 250 | 323 |

Peak resident memory was 4.2 to 4.6 MiB. Selecting a subset of CSV columns is not supported, so that workload is absent.

The background sync was measured separately on CSV to JSONL, twelve interleaved runs on a busy host: median wall time 0.96 s without and 0.84 s with it, and main thread time blocked in `fsync` fell from 0.54 s to 0.18 s. Peak resident memory rose to 4.9 MiB. A full suite run of that build was too noisy to report.

A later run of the final build, with the background sync and optional compression, held every output digest. Its wall times ranged up to fourfold on a busy host, so they are not reported. Peak resident memory was 4.5 to 5.0 MiB with plain output and 6.3 MiB with `jsonl.zst` output, and the executable was 6.3 MiB. That run does not support a claim about compression speed or ratio: the generated rows repeat far more than real data.

The virtual disk read at 1.1 to 1.3 GB/s and wrote durably at about 490 MB/s, so a job that writes as much as it reads cannot reach 500 MB/s here. Sizes above 100 MB, other tools on this input and memory growth with size were not measured.

## Baseline against DuckDB, 2026-12-29

[baseline_benchmark.py](../benchmarks/baseline_benchmark.py) runs Blood and DuckDB on the same input under one CPU, 512 MiB and no swap, and compares every output record with values computed by the generator. The revision is commit 563742d, which is `v0.1.0-alpha.2`, built with Blood 0.0.25, executable SHA-256 `b67e553e41daf05a78afd0d555f234a00209589788d67004fc8d9b52abc17ece`. DuckDB is 1.4.3 with `threads=1` and `memory_limit='384MB'`. The host is an Ubuntu 24.04 x86-64 virtual machine with 2 vCPUs, 3 GB and an ext4 virtual disk, on a laptop that was also running other work.

The input has eight columns and about 200 bytes a row. `full` writes every value unchanged. `mixed` trims, casts an integer and a decimal, changes case and keeps half of the rows. The queries are recorded in each report, and the generators are seeded with the row count. Five rounds, tool order rotated, median with range in seconds. All 60 runs matched.

| Input | Case | Blood | DuckDB | DuckDB / Blood |
| --- | --- | --- | --- | --- |
| 100 MB, cold | full | 0.65 (0.59–0.97) | 1.33 (1.20–1.40) | 2.0 |
| 100 MB, cold | mixed | 1.78 (0.89–5.43) | 1.76 (1.19–2.47) | 1.0, a tie |
| 1 GB, cold | full | 11.06 (9.12–12.45) | 21.00 (15.91–30.34) | 1.9 |
| 1 GB, cold | mixed | 8.53 (7.58–8.88) | 11.98 (10.49–14.98) | 1.4 |
| 1 GB, warm | full | 5.21 (5.20–5.37) | 11.83 (11.47–11.93) | 2.3 |
| 1 GB, warm | mixed | 5.62 (5.58–6.01) | 10.74 (10.46–11.13) | 1.9 |

| 1 GB | Blood | DuckDB |
| --- | --- | --- |
| Peak process RSS | 5 MiB | 99–125 MiB |
| Peak cgroup memory, page cache included | 512 MiB, the limit | 512 MiB, the limit |
| Output bytes, full and mixed | 1,405,000,000 and 682,500,000 | the same |

The two tools do not promise the same durability. Blood syncs every part and its checkpoint as it goes. DuckDB was not asked to sync, and a `sync` after its run took up to 1.8 s at the median. Adding the sync time to both raises the ratios to at most 2.6. Times on this host vary widely, up to twofold between cold runs of one case, so treat small differences as noise. A 20–50× lead, which the roadmap holds as a question, was not observed.

Raw reports: [100 MB cold](../experiments/baseline/base-100-cold.json), [1 GB cold](../experiments/baseline/base-1000-cold.json), [1 GB warm](../experiments/baseline/base-1000-warm.json).

### Where the time goes

A build of the column selection work with symbols, 200 MB of input, `perf` with the `cpu-clock` event and `strace -c -w`. Cycle, branch and allocation counters are unavailable in this virtual machine.

| Case | Wall / user / system, s | Largest CPU cost |
| --- | --- | --- |
| full | 1.69 / 0.94 / 0.42 | Batch loop with the inlined record scanner, 15%, and value copying, 14% |
| mixed | 1.27 / 0.96 / 0.15 | Casts and encoding spread over several functions, none above 8% |
| 3 of 100 columns, flag last | 0.54 / 0.47 / 0.02 | Batch loop with the inlined scanner and field offsets, 66% |
| keep 1 of 1,000, flag first | 0.73 / 0.67 / 0.01 | Casing and encoding values of rows that are then dropped, about 25% |
| JSONL, large escaped unused string | 1.44 / 1.28 / 0.11 | `std.json` string parsing, 51% |

The disk read at 0.85–0.91 GB/s. Durable writes measured 183 and 284 MB/s in this session and 490 MB/s in an earlier one, so full output, which writes 1.4 bytes for each byte read, is close to the storage limit and the figure is not stable. The full-output case spends 0.9 s in `fsync` on the background thread. The guest uses the `hpet` clock source, which shows up as `read_hpet` in kernel samples. Raw data: [profile](../experiments/baseline/profile.txt), [system calls](../experiments/baseline/strace.txt). The system call tables in the first file lost their leading lines, which the second file has.

## Column selection and filtered rows, 2026-12-29

Two changes followed the profile. A row that has already failed a filter is still validated but its text is no longer encoded. A simple CSV record now builds field positions only for the selected columns, not for all of them. 200 MB of input, warm cache, the same host and limits, every output matched. Median seconds of 7 runs.

| Case | Before both | After the filter change | After both |
| --- | --- | --- | --- |
| keep 1 of 1,000, flag first | 0.52 | 0.42 | 0.44 |
| keep 1 of 2, flag first | 0.76 | 0.71 | 0.74 |
| 3 of 100 columns, flag first | 0.36 | 0.35 | 0.31 |
| 3 of 100 columns, flag in the middle | 0.37 | 0.36 | 0.33 |
| 3 of 100 columns, flag last | 0.39 | 0.35 | 0.33 |
| full | 0.98 | 0.96 | 0.99 |
| mixed | 0.94 | 0.94 | 0.95 |

The filter change saves 7 to 19% where rows are dropped. The offset change saves 6 to 11% on the wide cases. The small losses in the last column were measured again with 15 runs and did not repeat: 0.70 and 0.71 s for keep half, 1.04 and 1.03 s for keep all, 0.99 and 1.00 s for full output. Peak resident memory did not change. Raw reports: [three builds](../experiments/baseline/ab-05-06.json), [repeated controls](../experiments/baseline/ab-05-controls.json).

### Changes not made

| Candidate | Decision |
| --- | --- |
| Borrow the value instead of copying it before changing case | Built and measured twice with 15 runs: +1.5% on mixed and −1% on keep all, inside a spread of 1.0 to 1.9 s on a loaded host. Dropped, so the full suites were not run on it. Reports: [first](../experiments/baseline/ab-07.json), [repeat](../experiments/baseline/ab-07-repeat.json) |
| Skip escaped strings in unused JSONL values without `std.json` | Not made. It would need a second implementation of the standard library's escape and surrogate acceptance rules to keep rejects identical, for one input shape |
| Change the scanner | Deferred. It is inlined in the batch loop and was not separated from it by the profile |
| Change how parts are written or synced | Deferred. Sync already runs on a background thread and the ordering protects recovery |
| Transform batches in parallel | No-go for now. Every comparison is under a one-CPU quota, the host has too few cores to measure scaling, write headroom is unstable and can be near zero, and parallel batches would multiply the buffers behind the 5 MiB footprint. Revisit with a CPU-bound case, a measured storage margin and a memory budget |

## The build with column selection, 2026-12-29

Executable SHA-256 `61e2a7ddf1cde6257aa77b565b338d7bffbbaa4dc3218c845b753f86422a7573`, the same host, limits and DuckDB settings as the baseline, 200 MB of input, warm cache. Median of 3 runs in seconds with range; every run matched.

| Case | Blood | DuckDB | DuckDB / Blood |
| --- | --- | --- | --- |
| full | 0.99 (0.97–1.22) | 2.95 (2.19–2.98) | 3.0 |
| mixed | 0.94 (0.92–1.68) | 2.55 (1.67–4.02) | 2.7 |
| 3 of 100 columns, flag in the middle | 0.57 (0.30–0.64) | 2.68 (2.09–3.43) | 4.7 |
| keep 1 of 1,000, flag first | 0.67 (0.48–1.17) | 0.77 (0.75–1.95) | 1.15, within noise |
| JSONL, large escaped unused string | 2.65 (1.12–8.99) | 1.05 (0.59–1.11) | 0.4, Blood is slower |

Three runs on a host that was loaded at times give wide ranges, so read the ratios as rough. Peak RSS was 5 MiB for Blood and 62–100 MiB for DuckDB. These rows are not comparable with the 1 GB rows above.

Memory does not grow with input: the full-output job on 4,000,000,000 bytes and 20,000,000 rows finished in 37.4 s under the same limits with 4,992 KiB peak RSS, about the same as at 100 MB and 1 GB. A 1 GB comparison of this build was stopped after five runs on a loaded host and supports no conclusion.

Raw data: [comparison](../experiments/baseline/final-200-warm.json), [4 GB run](../experiments/baseline/final-memory-and-connector-probes.txt), [stopped 1 GB run](../experiments/baseline/final-1000-cold-partial.json).

## Adding one file to a history, 2026-12-29

[refresh_benchmark.py](../benchmarks/refresh_benchmark.py): 100 files of 20,000 rows are published, one more is added, and the same list runs again. The job is the mixed one above, 404,000,000 history bytes, cold cache, the limits above, median of 5 rounds in seconds with range. The final blood output matched value by value. DuckDB wrote the same number of bytes; this run did not check its values.

| Step | Blood `refresh` | DuckDB |
| --- | --- | --- |
| First 100 files | 7.94 (6.14–8.74) | |
| Add one file | 2.05 (1.36–2.80) | 0.25 (0.16–0.36) for the new file alone, 2.89 (2.17–3.18) with a SHA-256 of the history |
| Nothing new | 1.98 (1.26–2.07) | |
| Rebuild all 101 files | | 6.34 (4.86–6.85) |

Adding a file made Blood read all 404,000,000 bytes to check their content, check 273,000,000 committed output bytes, transform 4,000,000 bytes and write 2,730,000. Peak resident memory was 5 MiB, and DuckDB used 37–49 MiB. A refresh is therefore about 3 times faster than rebuilding, and about 8 times slower than a DuckDB job that trusts the history without reading it. DuckDB does not record which files an export holds or publish them as one generation. [Raw report](../experiments/baseline/refresh.json).

## Benchmark on GitHub runners

[The benchmark workflow](../.github/workflows/benchmark.yml) builds the checked out branch and a baseline branch, `main` by default, and runs the workload suite with both on Ubuntu 24.04 and 26.04. Ubuntu 22.04 is left out because its runner lacks the Clang 16 that Blood needs. Push a branch named `bench/...` to start it, or use Run workflow on the Actions page. Each job puts its tables in the run summary and in annotations, and uploads them with a description of the machine. The `jsonl.zst` workload runs on the candidate only.

Hosted runners are shared, so compare the two builds within one job. Do not compare MB/s between runners or with the tables above.

## Filtered CSV benchmark

The job reads CSV, applies an equality filter on the [typed pipeline](typed-pipelines.md) and writes JSONL.

Run `python3 benchmarks/filter_benchmark.py ./blood-etl --size-mb 100` on Linux with GNU time and systemd user scopes. Use a release build. Each 200-byte row contains a unique ten-digit ID, an alternating flag and 186 bytes of padding. The job keeps odd IDs and all three fields. This simple workload excludes quoted fields, casts and malformed rows.

The script runs five times with one CPU quota, 512 MiB of memory and no swap. It times process startup through exit with normal durable commits. It checks counts, order and every output value outside the timer. Cache state is uncontrolled. Record the build, compiler, host load and storage alongside the raw results.

Compare input MB/s by median and range and track the highest process RSS across runs. Process RSS excludes filesystem cache and does not establish total container memory.

The script checks only the work filesystem and requires 1.7 times input size plus 1 GiB free. Use `--work` to select an existing directory. Only one output set is kept at a time.

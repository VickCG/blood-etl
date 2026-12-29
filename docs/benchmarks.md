# Speed comparison with DuckDB and Sling

Measured on 2026-12-28. blood-etl was slower than DuckDB in every case, by 2 to 5 times, and used less than a tenth of its memory. Every counted run produced the expected rows. These results do not support calling blood-etl high performance.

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

- An Ubuntu 24.04 Multipass virtual machine with 2 vCPUs, 4 GB of memory and kernel 6.8.0, on a macOS host shared with other work.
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
- One Sling run of 1,635 s is excluded because the host slept during it. It was repeated, and the report keeps it under `excluded` with the reason.
- These numbers predate the changes measured in the workload suite below.

Not covered: other data types, wide or deeply nested rows, more than one CPU, database sources, and the cost of resuming after an interruption. [Recovery](recovery.md) covers correctness after interruptions.

Raw results: [512 MiB](../experiments/benchmark/compare-512mib.json), [2 GiB JSONL](../experiments/benchmark/compare-2gib-jsonl.json) and [2 GiB CSV](../experiments/benchmark/compare-2gib-csv.json).

## Reproduce

It needs Linux with systemd user scopes, GNU time, passwordless sudo to drop the page cache, DuckDB and Sling. Allow free disk space of about three times the JSONL input size. From the repository root:

```sh
work=$(mktemp -d)
tools="--blood ./blood-etl --duckdb $(command -v duckdb) --sling $(command -v sling)"
python3 benchmarks/compare_benchmark.py $tools --work "$work" --report report-512.json \
    --size-mib 512 --runs 3
python3 benchmarks/compare_benchmark.py $tools --work "$work" --report report-2048.json \
    --size-mib 2048 --runs 3 --tool blood --tool duckdb --workload jsonl
```

Use `--workload csv` and another report file for the CSV case. `--resume` keeps the runs already in the report and measures the rest. The generated input stays in the work directory.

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

## Benchmark on GitHub runners

[The benchmark workflow](../.github/workflows/benchmark.yml) builds the checked out branch and a baseline branch, `dev` by default, and runs the workload suite with both on Ubuntu 24.04 and 26.04. Ubuntu 22.04 is left out because its runner lacks the Clang 16 that Blood needs. Push a branch named `bench/...` to start it, or use Run workflow on the Actions page once the file is on `main`. Each job puts its tables in the run summary and in annotations, and uploads them with a description of the machine. The `jsonl.zst` workload runs on the candidate only.

Hosted runners are shared, so compare the two builds within one job. Do not compare MB/s between runners or with the tables above.

## Local CSV benchmark plan

Cap each input at **100 GB** (decimal). Measure the [typed pipeline](typed-pipelines.md) with CSV input, an equality filter and JSONL output. Typed filters currently require JSONL output. Keep unfiltered CSV copies and the historical comparison above in separate reports.

| Input | Purpose |
|---|---|
| 100 MB | Check the build and output before tuning |
| 1 GB | Compare the baseline and candidate on each optimization |
| 5 GB | Investigate changes in throughput or memory with size |
| 10 GB | Confirm sustained performance |
| 100 GB | Manual capacity test when storage permits |

Run `python3 benchmarks/filter_benchmark.py ./blood-etl --size-mb 100` on Linux with GNU time and systemd user scopes. Use a release build. Each 200-byte row contains a unique ten-digit ID, an alternating flag and 186 bytes of padding. The job keeps odd IDs and all three fields. This simple workload excludes quoted fields, casts and malformed rows.

The script runs five times with one CPU quota, 512 MiB of memory and no swap. It times process startup through exit with normal durable commits. It checks counts, order and every output value outside the timer. Cache state is uncontrolled. Record the build, compiler, host load and storage alongside the raw results.

Compare input MB/s by median and range and track the highest process RSS across runs. Repeat with alternating builds if ranges overlap. Prefer higher throughput with equal or lower peak RSS. Report tradeoffs explicitly. Aim for peak RSS below 16 MiB and growth of at most 2 MiB from 1 GB to 100 GB. Treat 500 MB/s as a stretch goal pending sustained measurements. Process RSS excludes filesystem cache and does not establish total container memory.

Check both host and guest free space before large runs. The script checks only the work filesystem and requires 1.7 times input size plus 1 GiB free. Use `--work` to select an existing directory. Only one output set is kept at a time.

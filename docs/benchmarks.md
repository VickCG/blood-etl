# Speed comparison with DuckDB and Sling

Measured on 2026-12-28 on a build of commit 58efbc2, which is older than `v0.1.0-alpha.1`. The released executable was not measured again. blood-etl was slower than DuckDB in every case, by 2 to 5 times, and used less than a tenth of its memory. Every counted run produced the expected rows. These results do not support calling blood-etl high performance.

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
- Where blood-etl spends its time has not been measured yet.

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

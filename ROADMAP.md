# First 90 days

These milestones are targets. Correctness and reproducible builds take priority over adding connectors.

| Days | Deliverable | Evidence |
| --- | --- | --- |
| 1–7 | Pin a Blood compiler and build a Linux x86-64 prototype | Clean build, bounded JSONL reads, crash experiment, dependency report for YAML, Parquet and PostgreSQL |
| 8–14 | Validate plans and run a JSONL-to-JSONL pipeline | Typed configuration, deterministic transforms, safe diagnostics and reject counts |
| 15–21 | CSV input and restartable output | Quoted newlines, partial batches, concurrent writer refusal and disk exhaustion tests |
| 22–30 | Parquet writer and read-only PostgreSQL snapshot experiment | Independent reader comparison and a measured large-file run |
| 31–45 | Incremental reads for sources with documented publication order | Three runs including an empty interval and an interrupted export |
| 46–60 | Local scheduling and observability | No overlapping writes, bounded retries and a machine-readable run summary |
| 61–75 | Prepare the first release candidate | Reproducible build, offline smoke test, dependency notices and published limitations |
| 76–90 | Evaluate pilot feedback | Record manual interventions, prioritize recurring failures and decide release scope |

## Recovery experiment

Use a seeded 2 GiB input on one CPU with 512 MiB of memory and swap disabled. Include legitimate duplicates, malformed rows, long UTF-8 fields and null values. Compare logical output by source position against an independent reference. Repeat with 30 seeded interruptions, including the window after publishing a part and before committing its cursor. Report peak memory, elapsed time, temporary disk and restart overhead.

The initial research targets are a core binary below 50 MB, peak process-tree RSS below 384 MiB and p95 validation startup below 100 ms over 30 runs. Report hardware, toolchain, compression and dataset alongside results. List any native runtime dependencies separately.

Defer global sorting, joins, distributed scheduling, dynamic plugins and hosted management until the local recovery contract is verified.

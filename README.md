# blood-etl

High-performance ETL in a single binary. No infrastructure required.

**Status: experimental.** The [native CSV and JSONL CLI](docs/pipelines.md) runs on Linux x86-64 with Blood 0.0.25. It supports [typed transformations](docs/typed-pipelines.md), configurable string projections and checkpoint recovery by byte offset. The tagline describes the project goal.

The first use case is exporting a file larger than available memory on a small Linux machine. If the job stops halfway through, the next run should resume from the last durable batch. A successful export must preserve valid duplicate rows and account for every rejected record.

## First milestone

1. Stream a finite JSONL file through bounded batches.
2. Trim selected fields, validate required values and separate invalid rows.
3. Write local output parts and publish a durable checkpoint.
4. Interrupt a run and compare its resumed output with an uninterrupted reference run.

SQLite transfers are built into the executable. The optional [PostgreSQL and Parquet connectors](docs/connectors.md) use external clients. The [roadmap](ROADMAP.md) lists the proposed acceptance tests.

## Contributing

Start with [CONTRIBUTING.md](CONTRIBUTING.md) and the [engineering guide](docs/engineering.md). The guide covers module boundaries, failure handling and connector tests.

[Codex instructions](AGENTS.md) are shared with [Claude Code](CLAUDE.md) through a direct import. Edit AGENTS.md to change shared instructions. For documentation checks run `python3 scripts/check_docs.py` from the repository root.

## License

[MIT](LICENSE)

## Experiments

The [Phase 0 Linux probe](experiments/phase0/README.md) includes a runnable Blood JSONL experiment, measurements and recovery limitations.

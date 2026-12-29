# Handoff of the coding checklist, 2026-12-29

The record that [the checklist](coding-tasks.md#verification-groups-and-handoff) asks for. Work started from commit 563742d, `v0.1.0-alpha.2`. Nothing was committed, pushed, tagged or published.

## Task status

| Tasks | Status | Evidence |
| --- | --- | --- |
| 01a–e | Done | [compare_benchmark_test.py](../tests/compare_benchmark_test.py), [reproduction notes](benchmarks.md#reproduce) |
| 02a–d | Done | [wide_data.py](../tests/wide_data.py), [oracle_test.py](../tests/oracle_test.py) |
| 03a–d | Done | [baseline and profile](benchmarks.md#baseline-against-duckdb-2026-12-29) |
| 04a–e | Done | [typed contract](typed-pipelines.md#selecting-columns-from-a-wider-csv), [example](../examples/wide-selection/plan.yaml), [typed_test.py](../tests/typed_test.py) |
| 05a–d | Done. No JSONL change, with the reason recorded | [parser_paths_test.py](../tests/parser_paths_test.py), [measurements](benchmarks.md#column-selection-and-filtered-rows-2026-12-29) |
| 06a–c | Done | [filter_test.py](../tests/filter_test.py), same measurements |
| 07a–c | Done. One experiment dropped, parallelism no-go | [changes not made](benchmarks.md#changes-not-made) |
| 08a–c | Done | [recovery](recovery.md#column-selection-and-refresh-2026-12-29) |
| 09a–d | Done | [refresh](refresh.md), [decision](engineering.md#decision-refresh-a-list-of-immutable-files-by-content), [refresh_test.py](../tests/refresh_test.py) |
| 10a–d | Done | [quickstart](quickstart.md), [cli_test.py](../tests/cli_test.py) |
| 11a, 11c | Done | [platforms](platforms.md) |
| 11b | **Open** | Needs demand evidence and a native runner |
| 12a, 12c | Done | [pilot](pilot.md). No session has happened |
| 12b | **Open** | Its condition is not met: no observed failures justify a UI |

Roadmap items 01–10 meet their criteria. Item 11 stays open for 11b. Item 12 needs observations from real participants.

## Behavior and compatibility

- Added: `source_columns` for wide CSV, `refresh` over a list of partition files, `preview`, `--progress` and `hint:` lines on failures.
- Changed: rows that fail a filter are no longer encoded, and simple CSV records build offsets only for selected columns. Output bytes are unchanged.
- Existing plans, checkpoints, exit codes, result JSON and the first diagnostic line are unchanged. A run of `v0.1.0-alpha.1` resumes. Earlier releases refuse plans with `source_columns` or `partitions` without touching anything.

## Walkthrough findings that led to changes

In a packaged release, a missing output directory, a missing input and a changed plan all printed only `E_PIPELINE: check config, source, lock and checkpoint`. A missing plan file and a typo both printed only `E_PLAN: invalid pipeline`. The first line and exit codes are kept and a `hint:` line now says which family of cause applies. It cannot yet name the exact file or setting.

## Defects found and fixed during the work

- A collection whose `generation.json` was deleted after publication was rebuilt from nothing, accepting changed history. The first refresh now writes an empty index first, and a lost index is refused.
- Two tests passed without doing what they claimed: an interrupted-refresh check never injected a kill, and a recovery check interrupted before the first manifest existed. Both are fixed.

## Commands and results

Executable SHA-256 `61e2a7ddf1cde6257aa77b565b338d7bffbbaa4dc3218c845b753f86422a7573`, Blood 0.0.25, Ubuntu 24.04 x86-64 virtual machines.

| Command | Result |
| --- | --- |
| `blood check`, `blood build --release`, `blood test` | Passed, 37 tests |
| `blood lint` | One advice that predates this work, `unmarked_copy` on `JobSummary` |
| `scripts/check_style.py`, `check_layers.py`, `check_docs.py`, `test_style.py`, `test_layers.py` | Passed |
| Suites: legacy, pipeline, typed, pending_export, first_checkpoint, sqlite_columns, unified_sqlite, decimal, streams_sqlite, compression, part_recovery, refusal, filter, cli, parser_paths, projection_recovery, refresh | Passed |
| connector, postgres_columns, streams_postgres, unified_postgres with PostgreSQL 16 | Passed |
| upgrade and refresh with `v0.1.0-alpha.1` built from its tag | Passed |
| disk_full, recovery with 2 GiB | No broken trial, 30 of 30 interruptions matched |
| Packaged quickstart on a new Ubuntu 24.04 virtual machine without Blood, a C compiler, DuckDB or psql | Every step as documented; an interrupted 1,500,000-row job resumed to identical output |

## Skipped checks and blockers

- CI and the release workflow have not run: nothing was pushed.
- The upgrade tests used `alpha.1`, which CI also uses. `alpha.2` was checked only for refusing the new plan members.
- No build or run on ARM64, macOS or Windows.
- No pilot session.
- The 1 GB comparison was made on the `alpha.2` build. For the new build it was stopped on a loaded host and replaced by a 200 MB comparison.
- `smoke_release.sh` was not run.

## Remaining risks

- The measurements come from virtual machines on a busy laptop. Timings vary widely.
- JSONL with large escaped strings is 2.5 times slower than DuckDB.
- Refresh reads all history every time. Its cost grows with history.
- A filter applies only to a column that is also written.
- Power loss and network file systems are untested.
- The new formats, `source_columns` and `generation.json`, become compatibility promises once released.

## Next unblocked task

Run CI and the release workflow on a branch, which needs the owner's approval to push. Then hold pilot sessions for 12.

# Contributing to blood-etl

Contributions are covered by the [Apache License 2.0](LICENSE). Open pull requests against `main` and follow [the Git workflow](.claude/rules/git-workflow.md).

## Set up

Build on Linux x86-64 with Blood 0.0.25 and Clang 16 or later. On other systems, use a Linux virtual machine. Python 3.11 or later runs the checks and integration tests. It is not needed by the executable.

```sh
blood pkg fetch
blood build --release -o blood-etl
```

Blood sources live in `src`, one directory per layer. Read the [project structure rules](.claude/rules/project-structure.md) before adding a file, and follow the [Blood conventions](.claude/rules/code-style.md). Both apply to people and coding agents.

## Checks

Run these from the repository root.

```sh
python3 scripts/check_style.py
python3 scripts/check_layers.py
blood lint
blood test
python3 tests/legacy_test.py ./blood-etl
python3 tests/pipeline_test.py ./blood-etl
python3 tests/typed_test.py ./blood-etl
python3 tests/pending_export_test.py ./blood-etl
python3 tests/first_checkpoint_test.py ./blood-etl
python3 tests/refusal_test.py ./blood-etl
python3 tests/filter_test.py ./blood-etl
python3 tests/cli_test.py ./blood-etl
python3 tests/parser_paths_test.py ./blood-etl
python3 tests/projection_recovery_test.py ./blood-etl
python3 tests/refresh_test.py ./blood-etl
python3 tests/oracle_test.py
python3 tests/compare_benchmark_test.py
python3 tests/suite_benchmark_test.py
```

| Test | Also needs |
| --- | --- |
| first_checkpoint_test.py, filter_test.py, projection_recovery_test.py, refresh_test.py | strace |
| connector_test.py | PostgreSQL server tools, psql, DuckDB and PyArrow |
| postgres_client_test.py, postgres_columns_test.py, unified_postgres_test.py, streams_postgres_test.py, postgres_verify_test.py | PostgreSQL server tools and psql |
| disk_full_test.py | strace, passwordless sudo, mkfs.ext4, DuckDB and PyArrow. See [recovery](docs/recovery.md) |
| recovery_test.py | strace, GNU time, systemd user scopes. See [recovery](docs/recovery.md) |

For documentation changes run `python3 scripts/check_docs.py` and `git diff --check`. Keep project documentation in English.

## Change workflow

1. Read [the engineering guide](docs/engineering.md). For a small fix, start with a failing test. For a public contract change, describe the user problem, example input/output, alternatives, compatibility impact and rollback plan in an issue or the PR.
2. Work on a short-lived branch. Keep changes reviewable and separate refactors from behavior changes. Use synthetic fixtures and a disposable directory. Never attach customer files or connection strings.
3. Use the pinned compiler and run the checks above. Include any failing seed or replay command. Label examples that do not run yet as proposals.
4. Update interface documentation and the changelog for user-visible changes. Record a short architecture decision for changes to cursor semantics, persistence, delivery guarantees, dependency model or supported platforms.
5. Report suspected security problems as described in [SECURITY.md](SECURITY.md). Keep sensitive details out of public issues.

## Releases

1. Move the changelog entries under the new version and write `docs/releases/vVERSION.md`.
2. Push a `release/vVERSION` branch. The Release workflow builds the archive and qualifies that executable without publishing it.
3. Merge the branch to `main` through a pull request, then push the annotated tag `vVERSION` on the merged commit. The same workflow runs again and publishes a pre-release only if every job passes.
4. Download the published archive, verify its checksum and run `scripts/smoke_release.sh` on it.

To package by hand, run `scripts/package_release.sh VERSION BINARY OUTPUT_DIR` with a clean release build.

## Pull request checklist

- [ ] Explain the user-visible outcome and how to reproduce it.
- [ ] List tests run, relevant platform and any checks skipped.
- [ ] Document changes to memory bounds, retry behavior, state compatibility and failure recovery, or mark them unaffected.
- [ ] Include baseline and comparable measurements for performance claims.
- [ ] Explain new dependencies, distribution rights and packaging impact.
- [ ] Confirm examples and logs contain no secrets or real customer data.

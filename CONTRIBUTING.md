# Contributing to blood-etl

Contributions are covered by the [Apache License 2.0](LICENSE). Open pull requests against the `dev` branch.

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
```

| Test | Also needs |
| --- | --- |
| first_checkpoint_test.py | strace |
| connector_test.py | PostgreSQL server tools, psql, DuckDB and PyArrow |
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
3. Merge to `main`, then push the tag `vVERSION` on the merged commit. The same workflow runs again and publishes a pre-release only if every job passes.
4. Download the published archive, verify its checksum and run `scripts/smoke_release.sh` on it.

To package by hand, run `scripts/package_release.sh VERSION BINARY OUTPUT_DIR` with a clean release build.

## Local documentation checks

Run `python3 scripts/check_docs.py` and `git diff --check` from the repository root. The documentation check uses only the Python standard library. Keep project documentation in English.

## Pull request checklist

- [ ] Explain the user-visible outcome and how to reproduce it.
- [ ] List tests run, relevant platform and any checks skipped.
- [ ] Document changes to memory bounds, retry behavior, state compatibility and failure recovery, or mark them unaffected.
- [ ] Include baseline and comparable measurements for performance claims.
- [ ] Explain new dependencies, distribution rights and packaging impact.
- [ ] Confirm examples and logs contain no secrets or real customer data.

## Maintainer policy proposed for launch

- Before inviting contributions, test the private security contact, add CODE_OF_CONDUCT.md, verify dependency licenses and redistribution notices, and document who decides contested changes.
- On pull requests run a clean pinned build, formatting check if supported, unit and contract tests, a small crash/restart test and a CLI smoke test. Keep untrusted PR jobs read-only without release credentials. Pin external actions to reviewed full commit SHAs and schedule dependency updates.
- Run large memory tests, seeded crash tests and database integration tests separately on a schedule and before release. Avoid noisy wall-clock thresholds on shared CI runners.
- Protect the default branch with passing required checks once configured. Seek independent review for changes affecting durability or public data exposure. A solo maintainer should record a second-pass review and residual risks when no reviewer is available.
- Release from a reviewed tag. Verify a clean install on the stated target, run a previous-state upgrade test, and publish checksums, dependency notices, a changelog and rollback instructions. Keep release permissions separate from PR tests. Document breaking changes even during 0.x.

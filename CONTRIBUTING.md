# Contributing to the lightweight ETL project

This is a pre-bootstrap contribution guide. Contributions are covered by the [MIT license](LICENSE). Target the dev branch for integration. The Blood toolchain and private reporting channel still need to be confirmed before release.

Read the [shared Blood conventions](.claude/rules/code-style.md) and run `python3 scripts/check_style.py` before submitting code.

## Change workflow

1. Read [the engineering guide](docs/engineering.md). For a small fix, start with a failing test. For a public contract change, describe the user problem, example input/output, alternatives, compatibility impact and rollback plan in an issue or the PR.
2. Work on a short-lived branch. Keep changes reviewable and separate refactors from behavior changes. Use synthetic fixtures and a disposable directory. Never attach customer files or connection strings.
3. After package bootstrap, use the repository-pinned compiler, run `blood test` from the package and follow the build instructions in the project README. Include any failing seed or replay command. Until bootstrap, label examples as proposals.
4. Update interface documentation and the changelog for user-visible changes. Record a short architecture decision for changes to cursor semantics, persistence, delivery guarantees, dependency model or supported platforms.
5. For suspected security issues, use the project's private reporting channel once enabled. Keep sensitive details out of public issues.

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

- Before inviting contributions, publish an English README with a tested offline quickstart, supported targets, limitations, exit codes and recovery example. Verify dependency licenses and redistribution notices. Add LICENSE, SECURITY.md with a tested private contact, CODE_OF_CONDUCT.md, issue forms and a PR template. Document who decides contested changes.
- On pull requests run a clean pinned build, formatting check if supported, unit and contract tests, a small crash/restart test and a CLI smoke test. Keep untrusted PR jobs read-only without release credentials. Pin external actions to reviewed full commit SHAs and schedule dependency updates.
- Run large memory tests, seeded crash tests and database integration tests separately on a schedule and before release. Avoid noisy wall-clock thresholds on shared CI runners.
- Protect the default branch with passing required checks once configured. Seek independent review for changes affecting durability or public data exposure. A solo maintainer should record a second-pass review and residual risks when no reviewer is available.
- Release from a reviewed tag. Verify a clean install on the stated target, run a previous-state upgrade test, and publish checksums, dependency notices, a changelog and rollback instructions. Keep release permissions separate from PR tests. Document breaking changes even during 0.x.

# Git workflow

Apply to every change. The repository follows GitHub Flow: `main` is the only long-lived branch and every change reaches it through a pull request. Commit subjects follow [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) and versions follow [Semantic Versioning](https://semver.org/).

## Branches

- Start from the latest `main`: `git fetch origin`, then `git switch -c <type>/<topic> origin/main`.
- `<type>` is one of the commit types below and `<topic>` is short kebab-case, for example `fix/manifest-offset`. `release/vVERSION` is reserved for release qualification.
- Keep one purpose per branch and merge it within a few days. Split larger work into pieces that each pass the checks.
- Do not add unrelated work to a branch and do not reuse it after it was merged. Delete it after the merge.
- Never commit on or push to `main`.
- Bring a branch up to date by merging `origin/main` into it. Do not force-push.

## Commit messages

- Write `type: summary` or `type(scope): summary` in English.
- Types are `feat`, `fix`, `perf`, `refactor`, `docs`, `test`, `build`, `ci`, `chore` and `revert`.
- The summary is imperative, starts in lower case, has no final period and keeps the whole subject within 72 characters.
- Use the body to explain why.
- Mark an incompatible change to CLI exit codes, stdout JSON, configuration or checkpoint formats with `!` before the colon and a `BREAKING CHANGE:` footer.
- Commits and pull requests appear only under the Git identity of the person who owns the work. Do not add an AI tool as author or co-author (`Co-Authored-By`), and add no "Generated with" line to a commit message or pull request description. This also applies to the squash commit message.

## Pull requests

- Target `main`. The title follows the commit format because it becomes the commit on `main`.
- Complete the checklist in [the contribution guide](../../CONTRIBUTING.md). Add the changelog entry for a user-visible change in the same pull request.
- Merge only after the `build` and `check` jobs passed, with squash merge.

## Releases

- Follow the release steps in [the contribution guide](../../CONTRIBUTING.md).
- A release is an annotated tag `vMAJOR.MINOR.PATCH`, with a suffix such as `-alpha.3` for a pre-release, on a commit of `main`. `main` may be ahead of the latest release.
- Never move or delete a published tag. A fix goes to `main` and ships in a new version.

## Parallel sessions

- A working folder belongs to one session at a time. When another session is using it, add your own: `git worktree add ../blood-etl-<topic> -b <type>/<topic> origin/main`. Remove it with `git worktree remove` after the merge.
- Do not switch the branch of a folder that another session uses, and do not commit its files.

## Unfinished work

- Before a session ends, commit its unfinished work on its own branch and push it. Start the subject with `wip:` and say in the message what was not verified. Squash merge keeps these subjects off `main`.
- Agents may commit and push to their own branch for this without asking. Opening or merging a pull request, tagging and publishing still need an explicit request.
- Do not keep work in stashes.

## Repository settings

GitHub and Cloudflare are expected to enforce these rules:

- A branch ruleset for `main` that requires a pull request, requires the `build` and `check` status checks, requires linear history and blocks force pushes and deletion.
- A tag ruleset for `v*` that blocks updates and deletion.
- Squash merging as the only merge method, with the pull request title as the commit subject, and automatic deletion of head branches.
- Cloudflare builds for the production branch only.

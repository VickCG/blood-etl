# Project structure

Apply when adding, moving, naming or splitting any file. `python3 scripts/check_layers.py` enforces the layers. Change the layout only together with that script, this file and the layout in README.md.

## Layout

| Path | Holds |
| --- | --- |
| src/core | Domain types, shared errors and shared limits. No effects |
| src/formats | CSV fields and record boundaries |
| src/transforms | Casts, filters and projections of one record. No effects |
| src/config | Plan loading and validation |
| src/storage | Durable file operations shared by runner and connectors |
| src/runner | Batches, manifest, restore and the legacy JSONL runner |
| src/connectors | External systems and their transfer state |
| src/cli | Arguments, dispatch, output and exit codes, and the C network filter that a command installs on itself |
| tests | Python integration tests and their data modules |
| benchmarks | Performance scripts |
| examples | One directory per runnable example, with its plan and input |
| docs | User contracts and the engineering guide |
| experiments | Raw benchmark and recovery results. Product code never imports them |
| scripts | Repository checks, their tests and release packaging |
| mcp | Optional MCP server that drives the command line: its own TypeScript package, lock and tests. It and the Blood sources cannot use each other |
| site | The landing page: its own Blood package, assets, build script, hosting settings and committed build in dist. It and the command line cannot use each other |

The repository root holds only the package manifest and project documents. Do not add source, test or data files there.

## Layer dependencies

| Layer | May use |
| --- | --- |
| core | nothing |
| formats | core |
| transforms | core, formats |
| config | core, transforms |
| storage | core |
| runner | core, formats, transforms, storage |
| connectors | core, storage |
| cli | every layer |

When a lower layer needs something from a higher one, move the shared definition down or pass the value in. Do not add an exception to the script.

## Where code goes

- A type used by two or more layers goes in core. A type used by one layer stays beside its only user.
- A pure decision about a record goes in transforms. Anything that reads arguments, files, the clock, the environment or a process does not.
- A rule about what a plan may contain goes in config.
- A new external system goes in its own file in connectors. It does not reach into runner.
- A new command is dispatched in cli and implemented in its layer.
- Anything that speaks MCP goes in mcp. It starts the executable and reads its JSON and published files. Blood code never needs it.
- Anything for the landing page goes in site. It follows the Blood conventions but not the layers of src.
- Errors and limits live in core when layers share them, and in the layer's own errors.blood or beside their user when not.

## Files and names

- One responsibility per file, named after what it holds: `manifest.blood`, `restore.blood`. No utils, common, helpers or misc files.
- Split a file when it gains a second reason to change. Do not split one responsibility only to shorten it. Hard limits are in [the code rules](code-style.md).
- Blood files and directories use snake_case. Documents in docs use kebab-case.
- Integration tests are `tests/<subject>_test.py`. Shared data or fixtures go in a module without the `_test` suffix.
- Blood unit tests are `test` blocks at the end of the file they test.
- Do not add a directory for one file of hypothetical future code.

## Adding a connector

1. Add `src/connectors/<system>.blood`, using transfer and client code already there.
2. Add the command in `src/cli/connector_commands.blood`.
3. Add integration tests in tests, covering the cases for a new connector in [the engineering guide](../../docs/engineering.md#4-acceptance-tests).
4. Document the command, limits and recovery in `docs/connectors.md` and add it to the command table in README.md.

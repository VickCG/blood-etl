# Unified pipeline: one file from source to table

Experimental. File sources only.

One command reads a CSV or JSONL file, applies casts and filters and loads the result into the columns of a PostgreSQL or SQLite table. An interrupted run resumes when the same command runs again.

## Plan shape

```yaml
version: 3
source: {format: csv, path: stores.csv, header: true}
target: {type: postgres, table: stores}
state: out/stores
columns:
  id: {type: integer, required: true}
  name: {from: store_name, trim: true}
  visits: {type: integer, empty_as_null: true}
```

Each key under `columns` is a target column. Every option has a default.

| Option | Default | Meaning |
| --- | --- | --- |
| from | the column name | Source field or header name |
| type | string | string, integer, float, decimal or boolean |
| trim | false | Trim before other checks |
| required | false | Reject null and empty values |
| empty_as_null | false | Write an empty string as null |
| casing | keep | keep, upper or lower |
| default | none | Value for a missing JSONL field |
| equals | none | Keep only matching rows |

`columns` must include `id` with type integer, and `id` is always required. The table rules of the [column load](connectors.md#table-columns) apply. Without a header, CSV fields follow the order of `columns`. The parent of `state` must exist. `state` and the SQLite path follow the connector path rules.

A SQLite target is `{type: sqlite, path: stores.db, table: stores}`. PostgreSQL connection settings stay in `PGHOST`, `PGPORT`, `PGDATABASE` and `PGUSER`. No credentials go in the plan.

`empty_as_null` is new behaviour. CSV cells are strings, so without it a nullable number column has no way to receive null and an empty cell is rejected. It is off by default to keep empty and null distinct.

## Several tables

`streams` loads several tables in one run. The key of each stream is its target table. `target` has no `table`, and every stream has its own `source` and `columns`.

```yaml
version: 3
target: {type: postgres}
state: out/nightly
streams:
  stores:
    source: {format: csv, path: stores.csv, header: true}
    columns:
      id: {type: integer}
      name: {trim: true}
  products:
    source: {format: jsonl, path: products.jsonl}
    columns:
      id: {type: integer}
      price: {type: decimal}
```

- Streams run one at a time in file order. Put a referenced table before the table that refers to it.
- Each stream keeps its state in `state/TABLE` and resumes on its own.
- The first failing stream stops the run and prints `E_STREAM` with its table. Earlier streams stay loaded. Run the same file again to continue.
- A finished stream stays finished. Adding a stream loads only the new one. Changing a finished stream is refused.
- A file holds 1 to 64 streams and is limited to 16 KiB.
- Success prints one JSON line with `complete` and a `streams` list of `table`, `rows`, `rejected`, `filtered` and `loaded`. Exit 3 means at least one stream rejected rows.

The whole file is checked before the first stream runs. Sources and tables are checked when their stream runs.

## How a run works

1. Compile the file into the existing typed pipeline and run it into `state`, with the current manifest, parts and reject files.
2. Load the parts in order, one transaction per part, using the column load.
3. After each commit, write `load.json` in `state`: target identity, parts loaded, last id and a seal.

Transformed parts, their manifest and rejects are in `state/staged`. A crash between a commit and the write of `load.json` loads that part again. The upsert leaves unchanged rows alone, so the replay changes nothing. A different plan, source file or target is refused once rows have been staged. Before that, correct the file and run it again with the same state directory. Running a finished job again changes nothing. To load again, use a new state directory.

`run PLAN` and `validate PLAN` recognise the new shape by its `source` key. Version 1 and 2 plans behave as before. Success prints one JSON line with `rows`, `rejected`, `filtered`, `loaded` and `complete`. Exit codes do not change. `validate` checks the file only, not the source or the table.

## Decisions

| Question | Choice | Not chosen |
| --- | --- | --- |
| Commit size | One transaction per part. Restart continues from the last loaded part and no transaction outlives the client timeout | One transaction for the whole file is all or nothing, but a large load can pass the 300 second limit and a restart begins again |
| Staging | Keep transformed parts on disk, then load | Streaming straight to the database needs a second recovery mechanism and a connection held open by the runner |
| Duplicate keys | `id` must increase strictly across the whole source, checked before each part loads | Accepting any order lets a repeated id in a later part silently overwrite an earlier row, or needs unbounded memory to detect |
| Key column | `id` only, as in the column load | Configurable keys change the column load, the order check and the state format together |
| Plan version | A new flat shape with `version: 3` | Adding a target to the nested version 2 shape keeps the parallel `columns` and `rules` lists |

## Consequences

- The target shows part of the file while a run is in progress or after it fails. Readers that need all or nothing must load into a separate table and swap it themselves.
- Rejected and filtered rows are not loaded. Rows loaded before a later failure stay.
- A source whose ids are not sorted fails. Sort it first.
- `state` needs disk for the whole transformed output.
- One connection and one transaction per part. A part is about 16 MiB of output.
- With a CSV header, the source must still contain exactly the listed fields.

## Check before loading

With a PostgreSQL target, a run reads the table definition before it transforms anything. It does so while no part has been loaded yet. A mismatch prints one `E_SCHEMA` line per problem with the table and column, and exits 1 without staging a row.

| Refused | Why the load would fail |
| --- | --- |
| Missing table or column | Nothing to write to. Tables are looked up in schema `public` |
| `id` without a primary key or unique constraint of its own | The upsert cannot match rows |
| Generated column or `GENERATED ALWAYS` identity | It cannot be written |
| Plan type that does not match the column | `string` needs a text-like column, `integer`, `float` and `decimal` need `smallint`, `integer`, `bigint`, `real`, `double precision` or `numeric`, `boolean` needs `boolean`. `json` and `jsonb` take any of them |
| Required column that the plan omits | It is `NOT NULL` without a default. Not checked when the table has a trigger, which may fill it |

The check does not try the data. Lengths, ranges, constraints and foreign keys are still enforced by the load.

`blood-etl check PLAN` runs the same check for every stream and writes nothing. It prints `{"valid":true,"schema":true}`.

## Reconcile after loading

`blood-etl verify PLAN` compares every staged row with the row of the same `id` in the table, on the columns of the plan. It prints one JSON line per table.

```json
{"table":"stores","rows":2500,"missing":0,"different":0,"matched":true}
```

- Exit 0 means every staged row is in the table with the staged values. Exit 1 with `"matched":false` means rows are missing or differ.
- Rows that the table holds and the file does not are not counted. Rejected and filtered rows are not compared.
- The run must be complete. The staged parts are checked against their checksum, and the plan and target must be the ones of the state directory. Otherwise it prints `E_VERIFY`.
- Changes that the application makes after the load show up as differences. So do triggers that rewrite values.
- It writes nothing to the table or the state directory. It needs permission to create temporary tables.
- PostgreSQL targets only.

## Not included

Database sources, named connections, parallel streams, incremental reads by `updated_at`, full refresh and generating a plan from a table.

Use `decimal` for money. `float` can round before the database sees the value. `decimal` is described in the [typed pipeline contract](typed-pipelines.md#contract) and needs a PostgreSQL target, because SQLite has no exact decimal type and would store a binary approximation.

## Tests

`python3 tests/streams_sqlite_test.py ./blood-etl` and `python3 tests/streams_postgres_test.py ./blood-etl` cover several tables. `python3 tests/unified_sqlite_test.py ./blood-etl` needs strace. It kills the run at each rename and sync call, resumes it and compares the table with the expected rows. `python3 tests/unified_postgres_test.py ./blood-etl` needs the PostgreSQL server tools and covers a failure in a later part and a replay. `python3 tests/postgres_verify_test.py ./blood-etl` covers the schema check and reconciliation.

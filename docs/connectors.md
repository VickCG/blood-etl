# Database, Parquet and Word connectors

Experimental Linux commands for Blood 0.0.28. SQLite and the PostgreSQL client are built into the executable through the official bsqlite and pg packages. Only the Parquet command needs a client, DuckDB, on a trusted PATH. The executable launches it directly with an argument vector. No shell or Python is needed at runtime. File-only plans remain independent of these tools.

| Command | Engine or external client tested | Result |
| --- | --- | --- |
| blood-etl pg-export TABLE DIR | built-in pg, Blood v0.0.28, PostgreSQL 16.16 | Read-only PostgreSQL snapshot or next delta |
| blood-etl pg-load FILE TABLE | built-in pg, Blood v0.0.28, PostgreSQL 16.16 | Transactional JSONB upsert |
| blood-etl sqlite-load FILE DB | built-in bsqlite, Blood v0.0.28 | Transactional upsert into etl_rows |
| blood-etl sqlite-export DB DIR | built-in bsqlite, Blood v0.0.28 | Read-only export of etl_rows |
| blood-etl pg-load-columns FILE TABLE | built-in pg, Blood v0.0.28, PostgreSQL 16.16 | Transactional upsert into [table columns](#table-columns) |
| blood-etl sqlite-load-columns FILE DB TABLE | built-in bsqlite, Blood v0.0.28 | Transactional upsert into [table columns](#table-columns) |
| blood-etl pg-schema TABLE | built-in pg | [Columns of a table](#inspecting-a-table) as JSON |
| blood-etl parquet FILE DIR | DuckDB CLI 1.4.3 | Zstandard-compressed rows.parquet |
| blood-etl docx-export FILE DIR TABLE | built-in zip and xml, Blood v0.0.28 | One table of a [Word document](#word-documents) as JSONL |

## Local example

Run from the repository root. Only the last two commands need the DuckDB CLI.

```sh
work=$(mktemp -d)
blood pkg fetch
blood build --release -o "$work/blood-etl"
cd "$work"
mkdir snapshot columnar
printf '%s\n' '{"id":1,"name":"Hà Nội"}' '{"id":3,"name":null}' > input.jsonl
./blood-etl sqlite-load input.jsonl stores.db
./blood-etl sqlite-export stores.db snapshot
./blood-etl parquet snapshot/part-0.jsonl columnar
duckdb -c "SELECT id, payload FROM 'columnar/rows.parquet' ORDER BY id"
```

Each transfer file must be immutable UTF-8 JSONL with one object per line, no duplicate keys, a positive signed 64-bit integer id in strictly increasing order, and records at most 1 MiB. Use regular files. Use private directories on a local filesystem and provide an empty existing directory for each new export. Temporary watermark files left by a killed first run do not count. Paths accept ASCII letters, digits, dots, underscores, hyphens and slashes and cannot begin with a hyphen.

To transform exported data, pass a committed part as input to a [typed plan](typed-pipelines.md). Retain id as an integer. Each connector invocation consumes one file. Preserve numeric part order when loading a multi-part export.

## SQLite

Databases remain ordinary SQLite 3 files. A load reads one line at a time inside one immediate transaction, and an export steps one row at a time. A failed or killed load leaves the previous committed contents. The parent directory must exist. A locked database fails without waiting. There is no time limit on SQLite work, so bound it from the calling job if needed.

The bsqlite writer checks an existing database before writing and refuses schema objects it cannot maintain, including expression indexes and virtual tables other than FTS5, even on unrelated tables. Such a database exits 1 unchanged. Exports require etl_rows payloads stored as text. A load strips the carriage return of a CRLF line before storing the payload.

Compared with the previous sqlite3 3.45.1 client on one 2-vCPU Ubuntu VM with 400,000 rows of about 230 bytes, a first load was slower (8.3 s against 3.4 s) and used more peak memory (29 MiB against 7 MiB). Reloading unchanged rows took 1.6 s against 2.5 s and export 1.5 s against 1.1 s. These are single observations that varied between runs, not a throughput claim.

## PostgreSQL

The client is built in. `psql` and libpq are not needed. It reads these variables, and credentials never go in job files or command arguments.

| Variable | Meaning |
| --- | --- |
| `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` | Required. A `PGHOST` that starts with `/` is the directory of a Unix socket |
| `PGPASSWORD`, `PGPASSFILE` | Password. Without either, `$HOME/.pgpass` is read. Lines are `host:port:database:user:password` with `*` and backslash escapes |
| `PGSSLMODE` | `prefer` (default), `require`, `verify-full` or `disable`. A Unix socket never uses TLS |
| `PGCONNECT_TIMEOUT` | Seconds to connect and sign in, 10 by default, at most 3600 |
| `PGTZ` | Session time zone |
| `PGOPTIONS` | Extra session settings, applied after the defaults, such as `-c statement_timeout=900000` |

Use a dedicated test database first.

> [!WARNING]
> Blood describes its TLS and cryptography as early pre-alpha and unaudited, and says not to use them in production. The client uses them for TLS connections and for password authentication. Keep the connection on a Unix socket, the same host or a network you trust.

Differences from `psql` and libpq, which earlier builds used:

- TLS always checks the certificate chain and the host name against the system trust store, also with `prefer` when the server offers TLS. A self-signed certificate is refused. There is no `verify-ca`, `PGSSLROOTCERT` is refused and client certificates are not supported.
- Password authentication is SCRAM-SHA-256. MD5 is not supported. A clear-text password is sent only when `PGSSLMODE=disable` or inside TLS.
- TCP is IPv4 only.
- Service files (`PGSERVICE`) and connection URIs are not read.

A failure prints `E_POSTGRES` with the SQLSTATE and, when the server names them, the table, column and constraint. It never prints the server message, which can contain row values. A value that a column would store differently prints `E_TYPE_MISMATCH` with the table and column.

The example below assumes two pre-existing tables.

```sql
CREATE TABLE public.stores (id bigint PRIMARY KEY CHECK (id > 0), name text);
CREATE TABLE public.store_archive (id bigint PRIMARY KEY, payload jsonb NOT NULL);
INSERT INTO public.stores VALUES (1, 'Hà Nội'), (3, NULL);
```

```sh
mkdir pg-snapshot
./blood-etl pg-export stores pg-snapshot
./blood-etl pg-load pg-snapshot/part-0.jsonl store_archive
```

Use lower-case SQL identifiers in public, up to 63 bytes, starting with a letter or underscore. Export reads the whole source row under repeatable-read, read-only isolation and streams it with `COPY`, so memory does not grow with the table. It publishes nothing unless the server reports the command complete and the received rows match its count. Load streams local JSONL with `COPY` into a temporary table and upserts it in one transaction. The target requires a unique id, a JSONB payload column and permission to create temporary tables. Unchanged payloads skip updates. Triggers and other external effects need their own idempotency policy.

A connection that fails or is lost is retried up to three times after 250, 500 and 1000 ms, and the whole transaction runs again. A connection lost during `COMMIT` has an unknown outcome, which the upsert makes safe to repeat. Each statement is limited to 300 seconds by `statement_timeout`. The client does not set TCP keepalive. A server or network that stops answering without closing the connection can leave a command waiting, so give scheduled jobs their own time limit.

## Inspecting a table

`blood-etl pg-schema TABLE` prints the columns of a table in schema `public`, in table order. It reads only the catalog.

```json
{"table":"stores","exists":true,"has_triggers":false,"columns":[{"name":"id","declared":"bigint","json_kind":"number","required":true,"generated":false,"unique":true}]}
```

`json_kind` is the JSON form the column keeps: `number`, `boolean`, `text`, `json` or `structured` for arrays and composites. `required` means `NOT NULL` without a default. `unique` means the column alone has a primary key or unique index. [Jobs check](unified-pipeline.md#check-before-loading) their table this way before loading.

## Table columns

`pg-load-columns FILE TABLE` and `sqlite-load-columns FILE DB TABLE` write each JSON key to the table column of the same name. The other load commands are unchanged.

```sh
printf '%s\n' '{"id":1,"name":"Hà Nội","visits":0}' '{"id":3,"name":"","visits":null}' > rows.jsonl
./blood-etl sqlite-load-columns rows.jsonl stores.db stores
```

The table must already exist with a column `id` that is a primary key or unique, such as `CREATE TABLE stores(id INTEGER PRIMARY KEY, name TEXT, visits INTEGER)`. Neither command creates or alters a table. The database file for SQLite must exist.

- Keys are lower-case SQL identifiers that match column names exactly. A repeated key or a key without a column fails the load.
- Every row in one file has the same keys. A column that is not in the file keeps its value on update and takes its default on insert. A `null` value writes NULL, which stays distinct from an empty string and from zero.
- Rows with a new id are inserted. Rows with a known id are updated only when a listed value differs, so loading the same file again changes nothing.
- The whole file commits in one transaction. One refused value, constraint violation or unknown column commits nothing and exits 1. An empty file succeeds without opening the database.

PostgreSQL converts each value to the column type and requires the stored value to read back as the same JSON value. A string in a number column, a fraction in an integer column, a number that `numeric(10,2)` would round and text that `varchar(3)` would cut are all refused. Write dates and times exactly as PostgreSQL prints them in JSON, such as `2026-12-28T10:00:00+00:00`. The printed offset of `timestamptz` follows the session time zone, so set `PGTZ` to the zone the file was written in. Column types without JSON equality after conversion are refused.

SQLite does not enforce column types, so the command checks them and accepts only these declarations.

| Declared type | Accepted JSON values |
| --- | --- |
| INTEGER, INT, BIGINT, SMALLINT | Whole numbers in the signed 64-bit range, null |
| REAL, DOUBLE, DOUBLE PRECISION, FLOAT | Numbers, null. A whole number must be exact as a double. Fractions are stored as IEEE 754 doubles |
| BOOLEAN, BOOL | true and false, stored as 1 and 0, null |
| TEXT, VARCHAR(n), CHAR(n) | Strings, null. SQLite does not enforce n |

A database with a table that declares `ON CONFLICT IGNORE` on a column is refused as a whole, even when another table is loaded. A table with any other declared type on a listed column is refused. Columns that the file does not list may have any type. Triggers on the table run as usual.

Run `python3 tests/sqlite_columns_test.py ./blood-etl` to check SQLite loads with no server, and `python3 tests/postgres_columns_test.py ./blood-etl` with the PostgreSQL server tools on PATH.

## Word documents

`blood-etl docx-export FILE DIR TABLE` writes one table of a `.docx` file to `DIR/table-TABLE.jsonl`. It needs no other program and no network. The command is not part of v0.1.0-alpha.2, so build from source.

```sh
mkdir tables
./blood-etl docx-export report.docx tables 1
```

The result reports the table, how many tables the document has and the size of this one, such as `{"table":1,"tables":2,"columns":3,"rows":2}`.

- `TABLE` counts the tables of the document body from 1, in reading order. Headers, footers, footnotes and text boxes are neither counted nor read. Text outside tables is not exported.
- The first row holds the column names, which must be distinct and nonempty. Every other row becomes one JSON object with the keys in column order. Every row needs the same number of cells.
- Every value is a string exactly as stored in the document, without trimming. An empty cell is an empty string. Paragraphs and line breaks in a cell become newlines, and tabs stay tabs. Pass the file to a [typed plan](typed-pipelines.md) with `"header": false` to cast and filter it.
- Hidden text is exported. A field, such as a date or a formula, gives the result Word saved last and is not recalculated.
- `DIR` must exist. The file is published in one step, so it is either complete or absent. An existing `table-TABLE.jsonl` is never replaced. A killed run can leave a temporary file in `DIR`.
- Unlike the other connector paths, `FILE` may contain spaces and non-ASCII letters.

A table that cannot be read without losing or guessing a value is refused as a whole. Nothing is written and the exit code is 1. Standard error holds a code, the table and the row, never cell text, and a `hint:` line.

| Code | Cause |
| --- | --- |
| `E_DOCX_FILE` | Not a `.docx` file, a damaged or cut one, or a password-protected one |
| `E_DOCX_NO_TABLE` | The document has fewer tables than `TABLE` |
| `E_DOCX_HEADER` | No first row, or an empty or repeated column name |
| `E_DOCX_SHAPE` | A row has more or fewer cells than the first |
| `E_DOCX_MERGED` | Merged cells |
| `E_DOCX_NESTED` | A table inside a cell of this table |
| `E_DOCX_TRACKED` | Tracked insertions, deletions or moves in the table |
| `E_DOCX_CONTENT` | A picture, symbol character, equation, text box, automatic list number, form check box or list, or unfilled placeholder in a cell |
| `E_DOCX_TOO_LARGE` | The file is over 16 MiB, its document over 64 MiB, a table over 512 columns or a row over 1 MiB |
| `E_DOCX_EXISTS` | The output file is already there |

The whole document is held in memory. In one run on an Ubuntu virtual machine, a 150,000 row table with 48 MB of document XML took 0.7 seconds and 53 MiB of peak RSS. Test files were generated by the test suite and by python-docx. Documents saved by Microsoft Word, Google Docs or LibreOffice have not been tried.

Run `python3 tests/docx_test.py ./blood-etl` to check the command with no other program.

## Incremental contract and recovery

An export directory belongs to one append-only source. The first run publishes a snapshot. Later runs query rows above last_id. Use only a source whose committed rows become visible in increasing id order. Sequence allocation alone does not guarantee publication order. Late inserts below the watermark, changes to older keys and deletes require a new snapshot in another directory. This limitation also applies to SQLite after upserts.

Readers consume only part-0.jsonl through part-(parts minus one).jsonl referenced by watermark.json. An empty run adds no part. A single writer locks the directory, verifies the state seal and rescans prior output checksums before requesting new rows. The checksum protects against accidental file changes. Verification cost grows with existing output. PostgreSQL identity uses connection settings and table name. SQLite identity uses device and inode. Begin a new directory after a restore or table replacement.

The client writes a private pending file. Blood checks row order and sizes, syncs the file, renames it, syncs the directory and finally publishes a durable watermark. A failed delta restarts from the previous id. An orphan at the next part index can be replaced. A failed run removes its pending file, or prints `W_CLEANUP` to stderr if it cannot. A killed run can leave one behind. The next export removes it after locking the directory and verifying the watermark, so a refused directory stays unchanged. Keep space for the entire pending delta. The line limit is checked after client export.

Parquet stores a BIGINT id and a UTF-8 payload containing the entire JSON object. This preserves heterogeneous records without sampling to infer business columns. The command refuses to replace rows.parquet. DuckDB uses one thread and a 128 MB internal memory setting. External client memory is separate from the Blood process.

## Failure handling and tests

Success prints JSON and returns zero. Invalid connector settings return 2. Other failures return 1. Client, server and engine messages are suppressed to keep credentials and source data out of CLI logs. The DuckDB client has a 300-second timeout. Replays require an idempotent target.

Run `python3 tests/connector_test.py ./blood-etl` from the repository root after building the executable. Install PostgreSQL server tools including initdb and pg_ctl, psql and the DuckDB CLI on PATH, and PyArrow for independent file verification. Python's sqlite3 module reads the SQLite output independently. Run as an unprivileged user. The test creates and stops its own temporary PostgreSQL cluster on a private Unix socket. It does not use an application database.

`python3 tests/postgres_client_test.py ./blood-etl` covers passwords over TCP, retries, a connection cut during an export and a killed export. Run `python3 tests/pending_export_test.py ./blood-etl` to check that failed exports leave no pending files. It needs no PostgreSQL server.

### Built-in client against psql

[postgres_benchmark.py](../benchmarks/postgres_benchmark.py) ran a version 3 job that loads 200,000 rows of four columns into an empty table, on an Ubuntu 24.04 virtual machine with PostgreSQL 16.16 on the same host over a Unix socket. It alternated the last build that used `psql` with a build that has the built-in client and a cheaper type check, five runs each.

| Source | psql build, median (s) | Built-in client, median (s) | Peak RSS, psql build | Peak RSS, built-in |
| --- | ---: | ---: | ---: | ---: |
| CSV | 7.47 | 5.84 | 8.6 MiB | 7.1 MiB |
| JSONL | 5.73 | 4.52 | 8.6 MiB | 7.0 MiB |

The CSV runs ranged from 5.1 to 9.1 s, too widely to claim a difference. JSONL ranges did not overlap. With the old type check still in place the two clients took about the same time, so the gain comes from the check and not from the client. Peak RSS is the largest single process and excludes the server.

### Earlier smoke measurements with psql

On an Ubuntu 24.04 x86-64 virtual machine, the Blood 0.0.25 release build moved 100,000 synthetic rows with a numeric id and an 80-character label. Each run created a private PostgreSQL 16.16 cluster and compared all imported payloads with the source. Timings include client startup and the transfer, excluding setup and comparison. No resource quota was imposed.

| Direction | Three recorded elapsed times (s) | Median (s) |
| --- | --- | --- |
| PostgreSQL to JSONL | 1.978, 1.258, 2.970 | 1.978 |
| JSONL to PostgreSQL | 1.828, 1.415, 5.687 | 1.828 |

These local observations vary with VM load. They do not establish sustained throughput or memory bounds. Separate tests verify a PostgreSQL snapshot through typed transformation and DuckDB Parquet output with PyArrow 18.1.0, and exercise interruption, checksum mismatches, repeated loads, database rollback and simulated connection failures.

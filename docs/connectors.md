# Database and Parquet connectors

Experimental Linux commands for Blood 0.0.25. SQLite is built into the executable through the official bsqlite package. PostgreSQL and Parquet commands need their client on a trusted PATH. The executable launches clients directly with argument vectors. No shell or Python is needed at runtime. File-only plans remain independent of these tools.

| Command | Engine or external client tested | Result |
| --- | --- | --- |
| blood-etl pg-export TABLE DIR | psql 16.16 | Read-only PostgreSQL snapshot or next delta |
| blood-etl pg-load FILE TABLE | psql 16.16 | Transactional JSONB upsert |
| blood-etl sqlite-load FILE DB | built-in bsqlite, Blood v0.0.25 | Transactional upsert into etl_rows |
| blood-etl sqlite-export DB DIR | built-in bsqlite, Blood v0.0.25 | Read-only export of etl_rows |
| blood-etl parquet FILE DIR | DuckDB CLI 1.4.3 | Zstandard-compressed rows.parquet |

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

Use explicit PGHOST, PGPORT, PGDATABASE and PGUSER settings. Provide credentials through the client's own configuration, such as PGPASSFILE. Do not put credentials in job files or command arguments. Use a dedicated test database first. The following example assumes two pre-existing tables.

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

Use lower-case SQL identifiers in public, up to 63 bytes, starting with a letter or underscore. Export reads the whole source row under repeatable-read, read-only isolation. The client fetches 64 records at a time. psql can lose output and still exit 0, so a second query in the same snapshot returns the row count and byte length, and the export publishes nothing unless the received file matches both. In one test of 400,000 rows of about 220 bytes on a shared VM this raised the median export time from 4.7 s to 6.0 s over seven runs each. Load stages local JSONL via psql copy in one transaction. The target requires a unique id, a JSONB payload column and permission to create temporary tables. Unchanged payloads skip updates. Triggers and other external effects need their own idempotency policy.

## Incremental contract and recovery

An export directory belongs to one append-only source. The first run publishes a snapshot. Later runs query rows above last_id. Use only a source whose committed rows become visible in increasing id order. Sequence allocation alone does not guarantee publication order. Late inserts below the watermark, changes to older keys and deletes require a new snapshot in another directory. This limitation also applies to SQLite after upserts.

Readers consume only part-0.jsonl through part-(parts minus one).jsonl referenced by watermark.json. An empty run adds no part. A single writer locks the directory, verifies the state seal and rescans prior output checksums before requesting new rows. The checksum protects against accidental file changes. Verification cost grows with existing output. PostgreSQL identity uses connection settings and table name. SQLite identity uses device and inode. Begin a new directory after a restore or table replacement.

The client writes a private pending file. Blood checks row order and sizes, syncs the file, renames it, syncs the directory and finally publishes a durable watermark. A failed delta restarts from the previous id. An orphan at the next part index can be replaced. A failed run removes its pending file, or prints `W_CLEANUP` to stderr if it cannot. A killed run can leave one behind. The next export removes it after locking the directory and verifying the watermark, so a refused directory stays unchanged. Keep space for the entire pending delta. The line limit is checked after client export.

Parquet stores a BIGINT id and a UTF-8 payload containing the entire JSON object. This preserves heterogeneous records without sampling to infer business columns. The command refuses to replace rows.parquet. DuckDB uses one thread and a 128 MB internal memory setting. External client memory is separate from the Blood process.

## Failure handling and tests

Success prints JSON and returns zero. Invalid connector settings return 2. Other failures return 1. Client and engine diagnostics are suppressed to keep credentials and source data out of CLI logs. External client invocations have a 300-second timeout. Only psql exit status 2 triggers up to three retries with 250, 500 and 1000 ms delays. A disconnected load can have an ambiguous commit outcome. Replays require an idempotent target.

Run `python3 tests/connector_test.py ./blood-etl` from the repository root after building the executable. Install PostgreSQL server tools including initdb and pg_ctl, psql and the DuckDB CLI on PATH, and PyArrow for independent file verification. Python's sqlite3 module reads the SQLite output independently. Run as an unprivileged user. The test creates and stops its own temporary PostgreSQL cluster on a private Unix socket. It does not use an application database.

Run `python3 tests/pending_export_test.py ./blood-etl` to check that failed exports leave no pending files. It needs no PostgreSQL server.

### Local smoke measurements

On Ubuntu 24.04 x86-64 under Multipass, the Blood 0.0.25 release build moved 100,000 synthetic rows with a numeric id and an 80-character label. Each run created a private PostgreSQL 16.16 cluster and compared all imported payloads with the source. Timings include client startup and the transfer, excluding setup and comparison. No resource quota was imposed.

| Direction | Three recorded elapsed times (s) | Median (s) |
| --- | --- | --- |
| PostgreSQL to JSONL | 1.978, 1.258, 2.970 | 1.978 |
| JSONL to PostgreSQL | 1.828, 1.415, 5.687 | 1.828 |

These local observations vary with VM load. They do not establish sustained throughput or memory bounds. Separate tests verify a PostgreSQL snapshot through typed transformation and DuckDB Parquet output with PyArrow 18.1.0, and exercise interruption, checksum mismatches, repeated loads, database rollback and simulated connection failures.

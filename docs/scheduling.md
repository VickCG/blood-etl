# Local scheduling and run summary

Status: proposed on 2026-12-28, not implemented. Covers roadmap days 46–60: no overlapping writes, bounded retries and a machine-readable run summary.

## Decisions

| Question | Proposal | Not chosen |
| --- | --- | --- |
| Who schedules | A systemd timer starts the CLI once per tick | A daemon inside blood-etl adds a long-lived process to build and recover. cron has no job timeout and would need one added around it |
| Who retries | The CLI keeps its in-run retries. The next tick is the retry between runs | `Restart=on-failure` needs a new exit code to separate transient from permanent failures. Add it if waiting a full interval proves too slow |
| Where the summary goes | One JSON line, last on stderr, only when `BLOOD_ETL_JOB` is set | Extra stdout fields change a public contract. A file in the output directory makes a new directory look used |

Exit codes, stdout JSON, manifests and watermarks do not change. Stderr is unchanged unless the variable is set.

Consequence: a permanent failure, such as denied access or a full disk, runs again on every tick. Each attempt must fail without changing committed output or leaving new files.

## What can be scheduled

| Command | On a timer | Condition |
| --- | --- | --- |
| `pg-export`, `sqlite-export` | Yes. Each run publishes rows with ids above the watermark | Ids must become visible in increasing order. A lower id committed later is never exported. Updates and deletes of exported rows are not picked up |
| `run PLAN` | Only to resume one job | The input is fixed. A new input needs a new plan and an empty directory. A changed input fails |
| `pg-load`, `sqlite-load` | Not covered | Loads take no directory lock, so two files for one target can apply out of order |
| `parquet` | Not covered | It converts one file once and refuses to replace the result |

## Overlap

- systemd does not start a second copy of a service that is still running.
- Exports and pipeline runs already hold an exclusive lock on the output directory, which also covers a manual run beside the timer. The second process exits 1.
- Network filesystems are outside this design.

## Retries and timeouts

`pg-export` retries a lost connection (psql exit 2) three times, after 250, 500 and 1000 ms. Each attempt is limited to 300 s. A timeout is not retried. `sqlite-export` has no internal limit, so the unit must set one. A killed run resumes from the last commit on the next tick.

## Run summary

`BLOOD_ETL_JOB` names the job and turns the summary on. It must match `[a-z0-9_-]{1,63}`, otherwise the run exits 2 before touching files. The operator chooses it, so no path, table or DSN appears in the summary.

```json
{"summary_version":1,"job":"orders","command":"pg-export","exit_code":0,"duration_ms":1840,"added":{"rows":120,"rejected":0,"filtered":0,"parts":1},"error":null}
{"summary_version":1,"job":"orders","command":"pg-export","exit_code":1,"duration_ms":15,"added":{"rows":0,"rejected":0,"filtered":0,"parts":0},"error":{"code":"E_BUSY","stage":"lock","retryable":true}}
```

`added` counts what this run committed, including before a failure. The stdout JSON keeps its cumulative totals. A killed process writes no summary, so read its outcome from `systemctl status`.

| Code | Meaning | Retryable |
| --- | --- | --- |
| `E_CONFIG` | Invalid plan, path, table or connection setting | No |
| `E_BUSY` | Output directory or SQLite database is locked | Yes |
| `E_STATE` | Source, plan or checkpoint does not match | No |
| `E_CONNECTION` | Connection still failing after in-run retries | Yes |
| `E_TIMEOUT` | Client exceeded its limit | Yes |
| `E_CLIENT` | Any other client or database failure | No |
| `E_INPUT` | Malformed or oversized input | No |
| `E_IO` | Filesystem failure | No |

`stage` is one of `config`, `lock`, `restore`, `read`, `write` or `commit`. The existing stderr messages stay as they are. The record position that the [engineering guide](engineering.md#5-public-interface) asks for needs positions carried in errors, and is left for a later summary version.

## Units

`/etc/systemd/system/blood-etl-orders.service`:

```ini
[Unit]
Description=Export new rows from public.orders

[Service]
Type=oneshot
User=etl
UMask=0077
WorkingDirectory=/var/lib/blood-etl
EnvironmentFile=/etc/blood-etl/orders.env
ExecStart=/usr/local/bin/blood-etl pg-export orders orders
TimeoutStartSec=30min
MemoryMax=512M
```

`/etc/systemd/system/blood-etl-orders.timer`:

```ini
[Unit]
Description=Hourly export of public.orders

[Timer]
OnCalendar=hourly
RandomizedDelaySec=60
Persistent=true

[Install]
WantedBy=timers.target
```

The environment file sets `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` and `BLOOD_ETL_JOB`. Keep the password in the service user's `.pgpass`. Create the output directory first. Read summaries with `journalctl -u blood-etl-orders.service -o cat`. A configured pipeline unit also needs `SuccessExitStatus=3`, so that completion with rejects does not count as a failed unit.

## Implementation order

1. Done: remove pending export files. A failed run deletes its `.pending-export-<pid>` file, and the next run deletes files left by a killed one. [pending_export_test.py](../tests/pending_export_test.py) covers both.
2. Carry error class and stage through the runners and print the summary. Test each code, lock contention and the absence of secrets. Check that stdout and exit codes match the current behaviour with and without the variable.
3. Ship the units with documentation. Test on Linux that a slow run is not overlapped, and that a run killed at its timeout resumes on the next tick.

## Open limits

- Every run verifies all earlier parts, so run time grows with the output. A new directory starts again from id 0, so there is no way to rotate output yet. `duration_ms` makes the growth visible.
- Confirm with the pinned compiler that a lock failure can be told apart from other I/O errors. Without that, `E_BUSY` could hide a filesystem that does not support locks. Confirm the same for a locked SQLite database through bsqlite.
- Alerting is the operator's choice, for example through `OnFailure=`.

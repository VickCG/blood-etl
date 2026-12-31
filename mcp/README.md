# blood-etl-mcp

A local MCP server over stdio that runs registered [Blood ETL file delivery](../docs/file-exchange.md) jobs. It starts the `blood-etl` executable, reports progress and serves the small JSON reports of a finished delivery. Records stay in files. It has no database access and no tool that approves or publishes data.

The executable does not depend on this package. The same job runs with `blood-etl bundle job.json`, and both take the same lock.

## Job versions

A version 1 job and a [version 2 job](../docs/processing-policy.md) run through the same seven tools.
A version 2 run reports committed bytes but no processed bytes. A version 2 job whose policy has no
`quality` section has the `preview` feature only, and its run ends as `failed` with `E_UNSUPPORTED`.

## Requirements

- Linux x86-64 with a `blood-etl` build that has the `bundle` commands.
- Node.js 22.18 or later.
- The official TypeScript SDK, pinned in [package.json](package.json). It serves protocol `2025-11-25` and earlier through the initialize handshake, and newer revisions that the SDK supports.

```sh
npm ci
npm run build
BLOOD_ETL_BINARY=/absolute/path/to/blood-etl npm test
```

Without `BLOOD_ETL_BINARY` the tests are skipped.

## Configure

The server takes one file and reads it once at start:

```sh
node dist/src/main.js --config /srv/snapshots/adapter.json
```

```json
{
  "version": 1,
  "engine": "/opt/blood-etl/blood-etl",
  "engine_sha256": "<sha256 of the executable>",
  "job_root": "/srv/snapshots",
  "role": "operator",
  "allow_preview": false,
  "max_running": 1,
  "run_timeout_seconds": 3600,
  "stop_grace_seconds": 5,
  "jobs": {
    "stores-2026-12": { "directory": "run-42/attempt-01", "job_sha256": "<sha256 of job.json>" }
  }
}
```

`engine_sha256`, `allow_preview`, `max_running`, `run_timeout_seconds` and `stop_grace_seconds` are optional.

Whoever writes this file decides what the client may run. Each job is a `job.json` inside `job_root`. Its bytes must match `job_sha256` and its `directory` member must be that attempt directory as an absolute path. A server holds at most one attempt per run. Clients name jobs and runs, never paths, commands, plans or URLs. The executable is started with an empty environment.

## Tools

| Tool | Input | Result | Roles |
| --- | --- | --- | --- |
| `validate_pipeline` | `job_id` | Whether the job and source header are usable, and one code if not | operator |
| `preview_pipeline` | `job_id`, `max_rows` (1–20) | A sample of candidates and rejects, at most 32 KiB. Contains source values. Listed only with `allow_preview` | operator |
| `run_pipeline` | `job_id`, `request_id` | `run_id`, `attempt_id`, `status` | operator |
| `get_run_status` | `run_id` | `status`, `phase`, processed, committed and total bytes, rows | operator, reader |
| `cancel_run` | `run_id`, `attempt_id` | The state after the child has stopped | operator |
| `resume_run` | `run_id`, `attempt_id`, `request_id` | As `run_pipeline` | operator |
| `get_run_result` | `run_id` | Final state, quality decision, counts, manifest URI and digest, or a reason code | operator, reader |

Unknown members are rejected. A refused call returns `isError` with `{"code":"E_…"}`.

`status` is `accepted`, `running`, `cancelling`, `interrupted`, `failed`, `cancelled` or `completed`. `completed` means a delivery was published and verified. It says nothing about publication: read `quality_status`.

**Retries.** A `request_id` is bound to the operation and job. Repeating it returns the recorded run. Using it for something else gives `E_REQUEST_CONFLICT`. After a lost reply, send the same request again. An interrupted, failed or cancelled attempt restarts only through `resume_run`.

| Code | Meaning |
| --- | --- |
| `E_NOT_AUTHORIZED` | The job or run is not registered for this server |
| `E_ATTEMPT_MISMATCH` | The attempt is not the registered one |
| `E_BUSY` | This run has a producer, or `max_running` is reached |
| `E_NOT_OWNED` | A producer is running that this server did not start. It is left alone |
| `E_NOT_STARTED`, `E_NOT_RUNNING`, `E_NOT_FINISHED`, `E_RESUME_REQUIRED` | The run is not in a state for this call |
| `E_INVALID_DELIVERY`, `E_IDENTITY`, `E_LIMIT` | A file does not match the job or the manifest, or is too large |

Other `E_` codes come from [the executable](../docs/file-exchange.md#interruption-and-resume).

## Resources

`blood://runs/{run_id}/{attempt_id}/manifest`, `/quality` and `/summary` of completed runs, at most 64 KiB, verified against the manifest on every read. Parts and record streams are not exposed: the consumer reads them from its own copy of the attempt directory and verifies them itself.

## Reader sessions

`"role": "reader"` registers only `get_run_status`, `get_run_result` and the quality and summary resources, without run or baseline identifiers. Start such a server as a separate process for an assistant. A reader cannot start, cancel, resume or preview, and no report holds a source value.

A reader reconciles an interrupted run like any session, which can rewrite the server's own receipt and verify a published delivery. It never changes a delivery.

## Lifecycle

Receipts and request claims are kept in `job_root/.adapter-state`. When standard input closes, or on `SIGTERM`, the server stops its child and records the run as interrupted. After a crash of the server a child may still run: it is reported as `running` and no second one starts. Standard output carries only MCP messages.

Streamable HTTP and remote execution are not offered. A remote caller cannot assume it shares the delivery directory, and authenticated file transfer, tenant isolation, retention and audit would have to be designed first.

# pkg/pg source review

Question: can `pkg/pg` replace the `psql` client used by `pg-export` and `pg-load`?

Answer on 2026-12-28: not yet. Keep `psql`. A compile and live-server experiment is still worth running.

This is a reading of [pkg/pg](https://github.com/anomalyco/blood/tree/427981f4d5a53da52eaa1f70b75170bd23c2de46/pkg/pg) at commit 427981f, the v0.0.25 commit that [package.lock](../../package.lock) pins for the other packages. Nothing was compiled or run.

## Gates from the roadmap

| Gate | Found in the source | Consequence for the ETL |
| --- | --- | --- |
| Authentication | SCRAM-SHA-256, cleartext under restrictions and trust. MD5 is rejected. No client certificates or channel binding | MD5 servers stop working. The ETL would read the password itself, and `.pgpass` users lose support unless it is reimplemented |
| TLS maturity | TLS 1.3 only, documented as early pre-alpha and unaudited. The default `prefer` mode verifies the chain and hostname once the server accepts TLS | Not acceptable for production use. Servers limited to TLS 1.2, or with untrusted certificates, would fail where `psql` with default settings connects |
| COPY streaming | `copy_out` calls back per chunk. `CopyIn` is a push writer. Both avoid collecting the whole transfer | Sufficient in design. `query` and `simple_query` collect all rows, so they suit only bounded batches |
| Retries | No automatic retry. Server errors carry SQLSTATE | The ETL implements its current 250, 500 and 1000 ms retry itself |
| Ambiguous commits | `Conn.tx` does not report whether a failed `COMMIT` reached the server | Treat a lost connection at `COMMIT` as unknown. Replays still need the idempotent upsert |

## Other gaps

- [transport.blood](https://github.com/anomalyco/blood/blob/427981f4d5a53da52eaa1f70b75170bd23c2de46/pkg/pg/transport.blood): the connect deadline covers startup only. Later reads have no client-side timeout, and no cancel request is offered. A silent network failure can hang a run. Today each `psql` call is bounded to 300 s.
- TCP over IPv4 only. No Unix sockets or IPv6. [connector_test.py](../../tests/connector_test.py) uses a private Unix socket, and a `PGHOST` naming a socket directory would stop working.
- A protocol message may be up to 64 MiB, set by a constant. The ETL's 1 MiB record limit could be checked only after the row is buffered.
- The package tests that were read script the server over a simulated network. No test against a live PostgreSQL was found.
- The ETL would gain the `.Net` capability, which no current dependency needs.

## Design notes for an experiment

- Export with `COPY (SELECT row_to_json(source) ...) TO STDOUT` in CSV format with `\x01` and `\x02` as delimiter and quote, as the load path does. The default text format escapes backslashes and would alter the JSON.
- Run the export inside `tx_with` using `RepeatableRead` and `read_only`.
- Load through `CopyIn`, which keeps file reads out of a callback.

## Open checks

Run these with the pinned compiler against a disposable server over TCP.

1. Can a `copy_out` callback write files? The callbacks in the tests that were read only change in-memory state. If not, fetch 64 rows at a time from a cursor.
2. Peak memory and elapsed time against `psql` for the 100,000 row case in [connectors](../../docs/connectors.md#local-smoke-measurements), plus rows near 1 MiB.
3. Behaviour when the server stops responding during `COPY`.
4. Release binary size and dynamic dependencies with the package added.

Revisit adoption when reads can be bounded in time and the TLS warning is lifted, or when the supported scope is explicitly narrowed to trusted local TCP.

# File delivery of store snapshots (contract 1.0, experimental)

`bundle` turns one immutable export of store records into a directory of JSONL parts and JSON reports that another program can verify before it loads anything. Blood ETL reads and writes files only here. It takes no database URL, driver setting or credential, and opens no connection. The program that consumes the delivery owns every database operation and every publication decision.

This is an experimental, opt-in command added in v0.1.0-alpha.3. It does not change `run`, its manifests or its exit codes. A job of version 2 with a YAML [processing policy](processing-policy.md) is being built. Nothing it writes may be published yet.

## Commands

| Command | Action | Writes |
| --- | --- | --- |
| `bundle-check JOB` | Verify the job, its digests and the source header | Nothing |
| `bundle-preview JOB ROWS` | Print up to 20 candidates and rejects | Nothing |
| `bundle JOB [--progress]` | Publish the delivery, or resume it | The attempt directory |
| `bundle-status DIR` | Report `absent`, `running`, `interrupted` or `published` for an attempt | Nothing |

Exit codes: 0 published, 3 published with rejected rows, 1 refused or failed, 2 invalid usage, job or plan. A refusal prints `CODE: delivery refused` on standard error. Exit 0 or 3 means the delivery is complete and ready to verify. It never means the data may be published: read `quality.json`.

`bundle` prints one JSON object:

```json
{"run_id":"example-blocked","attempt_id":"attempt-01","state":"published","quality_status":"hold","counts":{"input":4,"valid":3,"rejected":1,"filtered":0,"unlocated":3},"manifest":"delivery/manifest.json","manifest_sha256":"…"}
```

`bundle-status` prints `state`, `phase` (`ingest`, `analyze` or null), `committed_bytes`, `input_bytes`, `rows` and `manifest_sha256`.

## Network

Every delivery command blocks socket creation for itself before it reads the job, so it cannot open a network or local connection. The filter needs Linux seccomp. Where it cannot be installed the command exits 1 with `E_SANDBOX` and writes nothing.

## Attempt directory

```text
<attempt>/
  input/              supplied by the caller, never modified
  producer-state/     private checkpoint and temporary sort files
  delivery/
    candidates/part-000001.jsonl
    rejected/part-000001.jsonl
    duplicates/part-000001.jsonl
    changes/part-000001.jsonl
    review/part-000001.jsonl
    quality.json
    summary.json
    parts.jsonl
    manifest.json     published last
```

A stream without records has no directory and no part. Ingestion mode delivers no `changes` or `review` streams. Give each attempt its own directory, readable and writable only by the accounts that run the producer and the consumer.

## Job

One JSON object of at most 16 KiB. Every member is required and no other member is accepted. See [the examples](../examples/store-delivery/populated/job.json).

| Member | Value |
| --- | --- |
| `version` | `1` |
| `mode` | `ingestion` or `comparison` |
| `run_id`, `attempt_id`, `workspace_id`, `source_id`, `snapshot_id`, `evidence_prefix` | 1–128 bytes of letters, digits, `.`, `_`, `:`, `-`, starting with a letter or digit |
| `sequence` | Integer of at least 1 |
| `directory` | The attempt directory. Letters, digits, `.`, `_`, `-` and `/` only. A relative path resolves against the working directory |
| `plan`, `input` | `{"path":"input/…","sha256":"…"}` |
| `coverage` | `complete` or `incomplete`, as established by whoever collected the source |
| `allow_empty` | Boolean. True declares that an empty snapshot is expected |
| `baseline` | `null`, or `{"id","path","sha256"}` of the last approved snapshot. Must be `null` in ingestion mode |
| `decisions` | `null`, or `{"version","path","sha256"}`. The file is fingerprinted and never interpreted |
| `thresholds` | `max_decline_percent`, `max_reject_percent` and `min_gps_percent` (null to disable), each 0–100 |

The SHA-256 of the job bytes identifies the attempt. A changed job, plan, input, baseline or decision file refuses the resume or the reread.

A comparison without a baseline is a first import. It is held with `NO_BASELINE`. A declared baseline that is missing or differs is refused with `E_BASELINE`.

## Plan

```json
{"version":1,"rules_version":"stores-1","format":"csv","columns":{"sourceRecordId":"store_code","countryCode":"country","name":"store_name","address":"address","latitude":"lat","longitude":"lng"},"extra_columns":"reject","fold_accents":true}
```

- `format` is `csv` or `jsonl`. `columns` names the source column of each field. `latitude` and `longitude` are optional and come together.
- `extra_columns` is `reject` (default) or `ignore`. The full CSV header is checked before any row. A missing, repeated or unexpected name stops the run with `E_SCHEMA`. A JSONL row with an unexpected member is rejected with `E_EXTRA_FIELD`.
- `fold_accents` adds accent-folded search keys.
- `rules_version` is copied into the delivery. Change it whenever a source-specific rule changes.

## Input

UTF-8, at most 1 GiB, at most 1 MiB per record. A CSV byte order mark is accepted. A CSV record may span lines inside quotes. Rows are numbered from 1, excluding the header, before any rejection. The evidence reference of row `n` is `<evidence_prefix>-n`. Keep the raw source: the delivery refers to it and does not copy it.

Failures of the whole file publish nothing: invalid UTF-8 (`E_SOURCE_ENCODING`), an oversized record or an unterminated quote (`E_SOURCE`), a header that does not match (`E_SCHEMA`).

## Field rules

| Field | Rule |
| --- | --- |
| `sourceRecordId`, `name`, `address` | Trim as JavaScript `String.prototype.trim` does. 1–2000 UTF-16 units. In JSONL a number is accepted for `sourceRecordId` only as a plain integer within ±(2⁵³−1) |
| `countryCode` | Exactly two capital ASCII letters, not trimmed |
| `latitude`, `longitude` | Decimal numbers within ±90 and ±180, both or neither, not (0, 0). In CSV a blank cell means absent. In JSONL a missing member means absent and `null` is rejected |

These rules are no looser than a schema that trims strings and coerces number-like values, and are stricter for numeric identifiers and for coordinate notation such as `0x10`. Exponent notation such as `1e1` is accepted. Identifiers keep their leading zeros and never pass through floating point. A consumer must validate each candidate again with its own schema.

## Records

`candidates`: one accepted row per line. `candidate` holds the values as read after trimming. `keys` holds search-only forms.

```json
{"row":2,"evidenceRef":"period-2-2","candidate":{"sourceRecordId":"002","countryCode":"VN","name":"Sample Tea Old Quarter","address":"14 Lý Quốc Sư, Hà Nội","latitude":21.0301,"longitude":105.849},"keys":{"name":"sample tea old quarter","address":"14 lý quốc sư, hà nội","nameFolded":"sample tea old quarter","addressFolded":"14 ly quoc su, ha noi"}}
```

Keys are NFC, lower case with whitespace collapsed. Folded keys also drop combining marks and map `đ` to `d`. NFC covers Latin letters and the combining marks U+0300–U+036F, which includes Vietnamese. Text of other scripts is left as read. Keys help to find candidates and never prove identity.

`rejected`: `{"row","evidenceRef","code","field"}`, one primary reason per row, never the row itself. `field` is null for record-level failures. A record that cannot be split into the declared fields is refused as a whole. Otherwise the reason is the first failure in the order `sourceRecordId`, `countryCode`, `name`, `address`, the value of `latitude`, the value of `longitude`, then the two as a pair.

| Codes | Meaning |
| --- | --- |
| `E_CSV`, `E_JSON`, `E_OBJECT`, `E_DUPLICATE_KEY`, `E_EXTRA_FIELD` | The record cannot be read as one row |
| `E_REQUIRED`, `E_TYPE`, `E_TOO_LONG`, `E_COUNTRY` | A field breaks its rule |
| `E_COORDINATE`, `E_COORDINATE_RANGE`, `E_COORDINATE_PAIR`, `E_COORDINATE_ORIGIN` | Invalid location |

`duplicates`: `{"key","row","evidenceRef","reason":"SAME_SOURCE_KEY","classification"}`, one member per line, `first`, `exact` or `conflicting` against the first. Duplicates annotate valid rows and are not subtracted from them.

`changes`: one line per source key that differs from the baseline, ordered by key bytes.

```json
{"entityKey":"003","classification":"MISSING","needsReview":false,"actionable":true,"formattingOnly":false,"changedFields":[],"reasons":[],"before":{"evidenceRef":"period-1-003"},"after":null,"rulesVersion":"stores-1","runId":"example-populated","baselineId":"baseline-1"}
```

`review`: `{"caseId","entityKey","reasons","members","refs"}`. A case is a routing flag and holds no decision.

## Comparison

Candidates and baseline are matched on `sourceRecordId` alone, by an external sort and merge in the attempt directory. Memory does not grow with the number of keys. The baseline is a JSONL file of `{"ref":"…","candidate":{…}}` with unique identifiers that satisfy the field rules.

| Classification | When | Actionable |
| --- | --- | --- |
| `ADDED` | New key | Yes. A newly observed listing, not a confirmed opening |
| `CHANGED` | The candidate differs | Yes, unless both the name key and the address key changed (`REUSED_KEY_SUSPECT`, review) |
| `MISSING` | Key of the baseline is absent | Only with complete coverage, otherwise `INCOMPLETE_FEED`. Never proof of a closure |
| `CONFLICT` | Rows of one key disagree | No, `SAME_KEY_CONFLICT`, review |
| `UNCHANGED` | Equal | Not listed |

`formattingOnly` marks a change whose search keys and location are equal. A removed location counts as a change of `latitude` and `longitude`. What to retain is the consumer's policy.

## Reports

`summary.json` holds the run identity, mode, row counts (`input = valid + rejected + filtered`), per-stream parts and rows, and entity totals: distinct keys, duplicate members, changes by class, review cases and baseline records.

`quality.json` holds `status` (`pass` or `hold`), `reasons`, coverage, counts, GPS coverage, duplicate and conflict keys, the baseline, the count change, the rejection rate and the applied thresholds. Rates are integer basis points, rounded down. A zero denominator gives 0.

| Reason | Condition |
| --- | --- |
| `INCOMPLETE_COVERAGE` | `coverage` is `incomplete` |
| `CONFLICTING_KEYS`, `DUPLICATE_KEYS` | At least one such key |
| `EMPTY_INPUT` | No valid row, unless `allow_empty`, complete coverage and no input row |
| `SHARP_DECLINE` | Distinct keys fell below the baseline by more than `max_decline_percent`, unless that approved empty case |
| `NO_BASELINE` | Comparison without a baseline |
| `REJECT_RATE` | Rejected share of input above `max_reject_percent` |
| `LOW_GPS_COVERAGE` | Located share of valid rows below `min_gps_percent` |
| `REVIEW_REQUIRED` | At least one review case |

A held delivery is complete and immutable. The consumer decides what to do and must recompute eligibility itself.

## Manifest and verification

`parts.jsonl` lists every part with `stream`, `ordinal`, `path`, `bytes`, `rows` and `sha256`. `manifest.json` holds `contract_version`, `producer`, run, attempt, sequence, workspace, source, snapshot, mode, `rules_version`, `baseline_id`, `decisions_version`, the digests of job, input, plan, baseline and decisions, `completion: "complete"` and the path, size and digest of `parts.jsonl`, `quality.json` and `summary.json`.

A reader must:

1. Reject a major version other than 1, a duplicate JSON member and invalid UTF-8.
2. Compare the manifest with the job it created. A digest detects corruption. It does not show who wrote a file.
3. Verify the three indexed files, then every part: safe relative path `<stream>/part-NNNNNN.jsonl`, ordinals from 1 without gaps, size, digest and row count.
4. Refuse symlinks, unlisted files and missing files.
5. Check `input = valid + rejected + filtered` and compare counts with the rows it read.
6. Never import by listing a directory.

[The test reader](../tests/delivery_data.py) does these checks. The [example bundles](../examples/store-delivery) are a populated, an empty and a blocked delivery. Run `blood-etl bundle job.json` inside one to verify it, or delete its `delivery` directory first to rebuild it.

Within 1.x a minor version may add members. Readers ignore members they do not know in reports and records. A removed or changed member needs a new major version.

## Interruption and resume

One process holds a lock on the attempt directory. A second one is refused with `E_LOCKED`. Parts are written under temporary names, synced, renamed and their directory synced before the checkpoint names them. The manifest is written after everything it describes, so an attempt has either no manifest or a complete delivery.

Run the same command again after a crash, a signal or a full disk. Ingestion continues after the last committed part. Comparison and reports are rebuilt. A published attempt is verified and reported again without rewriting. Temporaries the producer owns are removed. An unknown file under `delivery` stops the run with `E_UNEXPECTED_FILE` and is left in place.

| Code | Meaning | Next step |
| --- | --- | --- |
| `E_PLAN` | Invalid job or plan (exit 2) | Correct it in a new attempt |
| `E_SANDBOX` | The network filter could not be installed | Run on Linux x86-64 or ARM64 and allow seccomp |
| `E_PLAN_DIGEST`, `E_INPUT_CHANGED`, `E_BASELINE` | A supplied file does not match its digest or its rules | Export again as a new run |
| `E_IDENTITY` | The attempt directory belongs to another job | Use the original job or a new directory |
| `E_STATE` | Committed output or checkpoint does not verify | Quarantine the attempt and start another |
| `E_UNEXPECTED_FILE`, `E_SOURCE_KIND` | A file that should not be there, or is not a regular file | Inspect the directory |
| `E_LOCKED` | A producer is running | Wait |
| `E_LIMIT`, `E_RECORD_SIZE` | A size limit would be exceeded | Split the source |
| `E_IO` | Read, write or sync failed | Free space or fix permissions, then run again |
| `E_SCHEMA`, `E_SOURCE`, `E_SOURCE_ENCODING` | The source file cannot be read as declared | Fix the export |

## Limits

| Item | Limit |
| --- | --- |
| Input and baseline | 1 GiB each |
| Source record and delivered line | 1 MiB |
| `manifest.json`, `quality.json`, `summary.json` | 64 KiB each |
| Part | Closed once it reaches 4 MiB, at most 1024 per stream |
| Temporary disk | About three times the candidates and baseline together, in `producer-state/sort` |

Nothing is truncated to fit a limit.

## What the caller owns

- A minimal environment for the process. The command needs none. Verify the digest of the executable you start.
- Retention and deletion. Keep a delivery until its receipt is recorded and the audit period ends. Delete only attempts with no running producer. Rejects and evidence may still be sensitive.
- Source permissions, identity matching, review, approval, database writes and rollback.

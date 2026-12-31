# Processing policy (job version 2, in development)

A version 2 job describes how to process a store snapshot with a reviewed YAML file instead of the JSON plan of [contract 1.0](file-exchange.md). A policy with `quality` and `comparison` produces a [processing delivery](#processing-delivery): a quality verdict, keyed changes, review cases and, when the period passes, explicit write intents. The engine never writes to a database. A policy without those two sections can only produce a [held development delivery](#development-delivery). The contract is experimental and may still change. Version 1 jobs, plans and deliveries are unchanged. An earlier release refuses a version 2 job with `E_PLAN`.

## Job

One JSON object of at most 16 KiB. Every member is required and no other member is accepted.

| Member | Value |
| --- | --- |
| `version`, `contract` | `2` and `"2.0"` |
| `mode`, `run_id`, `attempt_id`, `sequence`, `workspace_id`, `source_id`, `snapshot_id`, `directory`, `evidence_prefix`, `coverage`, `allow_empty` | As in [contract 1.0](file-exchange.md#job) |
| `policy`, `input` | `{"path":"input/…","bytes":0,"sha256":"…"}` |
| `baseline` | `null`, or a file with `id` and a `revision` of at least 1. Must be `null` in ingestion mode |
| `decisions` | `null`, or a file with a `revision` |
| `references` | At most one file for each registered table, `aliases` and `divisions`, with `table` and `revision` |

A file is refused when its size or digest differs, and no two members may name the same path. There are no thresholds in the job: they belong to the policy.

## Policy

```yaml
policy_version: 1
rules_version: store-pilot-2
format: csv
extra_columns: reject
columns:
  sourceRecordId: store_code
  countryCode: country
  name: store_name
  address: address
  latitude: lat
  longitude: lng
derive:
  - {from: name, into: name_key, steps: [trim, nfc_latin, lower, collapse_whitespace]}
  - {from: address, into: address_key, steps: [trim, nfc_latin, lower, collapse_whitespace]}
  - {from: address_key, into: search_address, steps: [fold_accents]}
```

Every member above is required except `extra_columns`, which is `reject` by default. `format`, `columns` and the field rules are those of contract 1.0. The sections [`lookups`](#lookups), [`quality`](#quality), [`comparison`](#comparison) and [`matching`](#matching) are optional. `quality` and `comparison` are used together, and `matching` needs both. A section that is present is always applied in full or refused.

### Derived keys

`derive` runs in the declared order and fills `keys` of each candidate. `from` is `name`, `address` or an earlier `into`. `into` is a new lower-case name of at most 63 bytes that is not a field name. Field values in `candidate` are never changed.

| Step | Effect |
| --- | --- |
| `trim` | Remove leading and trailing white space as JavaScript `String.prototype.trim` does |
| `nfc_latin` | Compose Latin letters and the combining marks U+0300–U+036F, which covers Vietnamese. Other scripts are left as read |
| `lower` | Lower case, then compose again |
| `collapse_whitespace` | Replace each run of white space with one space and trim the ends |
| `fold_accents` | Drop combining marks and map `đ` to `d` |

`[trim, nfc_latin, lower, collapse_whitespace]` gives the `name` and `address` keys of contract 1.0.

### Lookups

`lookups` resolves an address to official division codes. It takes at most one entry.

```yaml
lookups:
  - from: address
    operation: resolve_hierarchy
    table: divisions
    aliases: aliases
    into: division_codes
    country: VN
    unit_types:
      - {prefix: "tỉnh", level: city, kind: province}
      - {prefix: "quận", level: district, kind: urban_district}
      - {prefix: "phường", level: ward, kind: ward}
    glued_numbers: [p, q]
    glued_names: {tpbm: "tp bm"}
    postal_code_digits: [5, 6]
```

`from` is `name`, `address` or a derived name. The job binds a `divisions` table, and an `aliases` table when the policy names one. Both are JSONL files that the caller owns: the current cities and wards, the former provinces, districts and wards with their successors, and other written forms of a name. The reference revision of the job is the effective period. A conflicting or impossible hierarchy refuses the run. Each candidate of a store in `country` gets a `division` with `status` (`ward`, `city`, `ambiguous` or `unresolved`), `level`, `code`, `parent`, `candidates`, `revision` and the written `evidence`. A tie is never broken. [The lookup tests](../tests/delivery_lookup_test.py) show the reference rows and the resolutions.

### Quality

```yaml
quality:
  max_decline_percent: 20
  max_reject_percent: 1
  min_gps_percent: null
  minimum_retained_percent: 50
  minimum_first_records: null
  hold_if_all_gps_lost: true
```

Every member is required. Percentages are integers from 0 to 100. Shares are computed in basis points and rounded down. A period is held for each reason that applies, in this order.

| Reason | Applies when | A period decision can release it |
| --- | --- | --- |
| `INCOMPLETE_COVERAGE` | `coverage` is `incomplete` | No |
| `CONFLICTING_KEYS` | A key has rows that differ | No |
| `DUPLICATE_KEYS` | A key has more than one row | Yes |
| `EMPTY_INPUT` | No row is valid and the job does not allow an empty source | Yes |
| `SHARP_DECLINE` | Distinct keys fell below the listed records of the baseline by more than `max_decline_percent` | Yes |
| `NO_BASELINE` | Comparison mode without a baseline | Yes |
| `REJECT_RATE` | Rejected rows divided by input rows exceed `max_reject_percent` | Yes |
| `LOW_GPS_COVERAGE` | Valid rows with coordinates divided by valid rows are below `min_gps_percent` | Yes |
| `RUN_QUALITY` | No row is valid, valid rows fell below `minimum_retained_percent` of the listed records, a first import has fewer than `minimum_first_records`, or every coordinate was lost | Yes |
| `REVIEW_REQUIRED` | A blocking review case has no verdict | No, decide the case |
| `REVIEW_OVERLOAD` | More than 10000 blocking cases | No |

An empty source that the job allows and whose coverage is complete passes `EMPTY_INPUT`, `SHARP_DECLINE` and `RUN_QUALITY`.

### Comparison

```yaml
comparison:
  key: sourceRecordId
  fields: [countryCode, name, address, latitude, longitude, division]
  on_missing: propose_unlist
  on_conflict: hold
  on_missing_location: retain_and_hide_if_address_changed
```

Every member is required and `fields` is the only one with a choice. Each key of the current snapshot or of the listed baseline has one class: `ADDED`, `CHANGED`, `MISSING`, `UNCHANGED` or `CONFLICT`. A change that keeps the folded name and address and the coordinates is marked `formatting_only`. A record that reappears after it was unlisted is `ADDED` with the reason `RELISTED`. A missing key never closes a store: on complete coverage it proposes an unlisting from this source.

A row without coordinates keeps the prior point as `retained`, hidden when the address changed or the point was already hidden. No coordinate is ever derived from an address.

### Matching

```yaml
matching:
  name_weight_bp: 4000
  address_weight_bp: 6000
  suggest_bp: 7500
  review_bp: 4500
  close_margin_bp: 1000
  far_meters: 500
  action: suggest_only
  address:
    version: street-1
    abbreviations: {p: phuong, q: quan, tp: thanh pho, dc: ""}
    numbered_prefixes: {p: phuong, q: quan}
    house_number_words: [so]
    unit_words: [tang, lau, kiosk]
```

Missing listed records are compared with new keys inside blocks of the same brand and area or the same house number and street. A block of more than 50 new records is not compared and is reported. The score is the weighted Jaccard similarity of name words and address words. A different house number or unit, points further apart than `far_meters`, close scores and one record matching several always need review. A comparison sends a key to review when its name and its address both change. With `matching` present it also does so when the new name shares no word with the old one. The weights add up to 10000 and `review_bp` does not exceed `suggest_bp`. A score reaches a threshold when it is equal or greater. The score is computed in binary floating point, so a pair whose exact value equals a threshold can fall just under it: weights 4000 and 6000, no shared name word and three of four address words give 0.44999999999999996, which stays below a `review_bp` of 4500. Equal scores are ordered by the new record ID. A match is only ever a suggestion: it changes no write intent.

`recovery: candidate-recovery-1` in the `matching` section adds candidates that the two blocks miss. In each comma-separated part of the written address, the last of the words `cho`, `ngo`, `ngach`, `hem`, `kiet` and `ga`, compared without accents, starts an anchor: the next two words that do not begin with a digit. Records that share an anchor and a name word of at least two characters are compared. A pair that the standard blocks do not report as plausible is added as `review` with the reason `RECOVERED_CANDIDATE`, whatever its score, so it is never a suggestion. The candidates that the standard blocks report are unchanged.

The 50 record limit applies to each anchor block and a skipped block is reported as `OVERSIZED_BLOCK`. A record with more than 32 anchor keys keeps the first 32 and is reported as `RECOVERY_KEY_LIMIT`. Each part is first read with the address `abbreviations` and `numbered_prefixes` of the policy, so `k: kiet` lets `k. Hoa Sữa` share an anchor with `kiệt Hoa Sữa`. No abbreviation is assumed: list one only where it has a single meaning in that source, because `k` can also stand for `khu` or `khối`. The reference rule has no such list. The same anchor in two cities collides, which a person has to settle. Without the member the section behaves as before.

### YAML subset

One document with a map at its root. Duplicate keys, anchors, aliases, tags and decimal numbers are refused. Nothing includes another file, runs an expression or reads the environment or the network.

| Limit | Value |
| --- | --- |
| Policy | 16 KiB |
| Nesting and nodes | 12 and 4096 |
| `derive` entries, steps of one entry | 16 and 8 |
| Reference file, decision file | 16 MiB each |
| Rows of a block that is still compared | 50 |
| Distinct versions of one key | 1000 |

## Commands

| Command | Result for a version 2 job |
| --- | --- |
| `bundle-check JOB` | Verify the job, its files, the policy and the input header. Prints `features`: `preview`, and `bundle` when the policy has `quality` and `comparison` |
| `bundle-preview JOB ROWS` | Print up to 20 candidates and rejects, marked `"evaluation":"sample"`. It says nothing about duplicates, coverage or changes |
| `bundle JOB` | Write a processing delivery, or resume it. Refuse with `E_UNSUPPORTED` when the policy has no `quality` |
| `bundle JOB --development` | Write a held development delivery. Refused with `E_UNSUPPORTED` for a policy with `quality`. A version 1 job does not take this option |
| `bundle-status DIR` | As in contract 1.0 |
| `bundle-export DIR` | Write CSV copies of a published delivery for an analyst. See [CSV exports](#csv-exports) |

## Processing delivery

`contract_version` is `2.1`. A reader of `2.0` must refuse it. The streams, in this order, are:

| Stream | One line per |
| --- | --- |
| `candidates`, `rejected` | Row, as in the development delivery |
| `duplicates` | Member of a repeated key, `exact` or `conflicting` |
| `changes` | Key that is not `UNCHANGED`: class, changed fields, reasons, before and after evidence, whether it is actionable and the decisions applied |
| `matches` | Plausible pair: score with its name and address parts, reasons, distance and fingerprint |
| `review` | Case that waits for a person: `case_id`, `kind`, `subject`, `fingerprint`, `reasons`, `actions`, `blocking` and evidence references |
| `ready` | Write intent. **Empty unless the period passed** |

`quality.json` holds `status` (`pass` or `hold`), `reasons`, `released`, `coverage`, `counts`, `metrics` with numerators and denominators, `thresholds`, `rules_version`, `authorization_fingerprint`, `review` and `matching` totals. `summary.json` holds `run_id`, `mode`, `counts`, the `comparison` totals, `operations` by kind, `held_keys` and the rows and parts of every stream.

### Baseline

One line per record that the consumer has approved for this source, all with the `revision` of the job.

```json
{"entityKey":"store-001","sourceRecordId":"001","evidenceRef":"p1-1","revision":7,"listed":true,"status":"open","observed":{"sourceRecordId":"001","countryCode":"VN","name":"Sample Tea","address":"1 Example Street"},"stored":{"name":"Sample Tea","normalizedName":"sample tea","addressLine":"1 Example Street","countryCode":"VN","latitude":null,"longitude":null,"locationOrigin":"observed","isLocationHidden":false,"cityCode":null,"wardCode":null},"rowHash":"…"}
```

A repeated key, another revision, an unknown member or a half of a coordinate pair refuses the run with `E_BASELINE`.

### Write intents

```json
{"operation_id":"op-000003","kind":"unlist","source_record_id":"003","entity_key":"store-003","expected":{"baseline_revision":7,"listed":true,"row_hash":"…"},"values":{"listed":false},"evidence":{"before":"p1-3","after":null},"reasons":["ABSENT_FROM_COMPLETE_SOURCE"],"decision_refs":[]}
```

`kind` is `create`, `update` or `unlist`. `create` and `update` carry every value to write, with explicit nulls, the observed record and `row_hash`: the SHA-256 of the JSON array of name, address, country, longitude, latitude and `null`. Operation identifiers follow the byte order of the keys and are the same on every run of the same job. A consumer applies the intents in one transaction after it has checked the revision, `expected` and its own authorization. It never infers a deletion from a record that has no intent.

### Decisions

The `decisions` file of the job holds one line per verdict: `id`, `workspaceId`, `sourceId`, `subject`, `fingerprint`, `verdict` (`approve` or `reject`), `policyVersion`, `reasons` and `revoked`. A line of another workspace or source refuses the run with `E_DECISION_SCOPE`, and revoked lines are ignored. A verdict applies only when subject and fingerprint match, so changed evidence opens the case again. Verdicts that disagree leave it open. The fingerprint of a key case includes `rules_version`, the one of the period includes the policy digest and the one of a pair includes `matching.address.version`; `policyVersion` is recorded and not compared. The engine keeps no decisions: a new run with a new decision file is how a held period moves on.

| Subject | Fingerprint | Effect |
| --- | --- | --- |
| A source record key | The `fingerprint` of its review case | `approve` plans the write and names the decision in `decision_refs`. `reject` holds that key back and lets the period pass |
| `period` | `authorization_fingerprint` of the held `quality.json` | `approve` releases the listed `reasons` that the table above allows. It is bound to source, input, baseline, policy and references |
| `pair:LEFT:RIGHT` | The `fingerprint` of the match | Marks the match `approved` or `rejected` |

A conflicting key can only be rejected. Coverage, conflicts and overload are corrected at the source, never approved.

## Development delivery

It exists to build and test readers of contract 2.0 for a policy that has no processing rules yet. It is not a result of processing a period: it has no quality rules, deduplication, comparison or write plan.

- `quality.json` is always `{"status":"hold","reasons":["RULES_NOT_IMPLEMENTED"],"coverage","counts"}`.
- The only streams are `candidates` and `rejected`, with the records of contract 1.0 except that `keys` holds the derived names of the policy. There is no `ready` stream, so there is nothing for a consumer to apply.
- `summary.json` holds `run_id`, `mode`, `counts` and `streams`. `streams` names both streams even when one has no parts.
- `parts.jsonl`, the part paths, checksums, limits, durability, resume and exit codes are those of contract 1.0: exit 3 means rows were rejected.
- `manifest.json` holds `contract_version` `2.0`, `producer`, the identity, `mode`, `rules_version`, `baseline_id`, `baseline_revision`, `decisions_revision`, the digests of job, input, policy, baseline and decisions, `references` with `table`, `revision` and `sha256`, `completion` and the three index files.

A reader rejects another major version, a `completion` other than `complete` and a delivery whose `summary.json` does not name both streams. The baseline and decision files are fingerprinted and not read. [The examples](../examples/store-processing) are one populated, one with rejected rows and one empty delivery.

## CSV exports

`bundle-export DIR` verifies the delivery of the attempt `DIR` against its manifest and writes
`exports/changes.csv`, `exports/review.csv`, `exports/rejected.csv` and `exports/index.json`. It prints
the index: the manifest digest, then the path, bytes, rows and SHA-256 of each file. It does not change
the delivery, and running it again writes the same bytes.

- Rows keep the order of the delivery. A file without rows still has its header.
- Every cell is quoted. Lines end with CRLF. The text is UTF-8 without a byte order mark.
- A missing or `null` value is an empty cell, so a CSV cannot tell them from an empty string. Lists are
  written as JSON.
- A value that starts with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading `'`, so a
  spreadsheet shows it as text. The JSONL streams keep the value as it was read.
- A rejected row is listed by its position, evidence reference, code and field, never by its text.

It exits 1 with `E_STATE` when there is no complete delivery or a file does not match its digest, and
with `E_CONTRACT` for a delivery of contract 1.0.

## Refusals

A refused policy exits 2 and prints a code with the place in the policy, never a value from it or from the input.

| Code | Meaning |
| --- | --- |
| `E_POLICY_SYNTAX`, `E_POLICY_DUPLICATE_KEY`, `E_POLICY_ENCODING` | Not a YAML document of the subset above. Syntax codes name the line and column when known |
| `E_POLICY_UNKNOWN_FIELD`, `E_POLICY_REQUIRED`, `E_POLICY_TYPE`, `E_POLICY_VALUE`, `E_POLICY_COLUMNS` | The named member breaks the schema |
| `E_POLICY_UNKNOWN_SYMBOL`, `E_POLICY_CONFLICT` | An unknown field or step, or a derived name used twice |
| `E_POLICY_UNSUPPORTED`, `E_POLICY_VERSION` | A section or version that this executable does not implement |
| `E_POLICY_LIMIT` | Too many entries or steps |

[The policy tests](../tests/delivery_policy_test.py) hold the policy above and each refusal, [the delivery tests](../tests/policy_delivery_test.py) read a development delivery and [the processing tests](../tests/processing_delivery_test.py) run several periods with a minimal consumer.

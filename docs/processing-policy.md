# Processing policy (job version 2, in development)

A version 2 job describes how to process a store snapshot with a reviewed YAML file instead of the JSON plan of [contract 1.0](file-exchange.md). This first stage covers field mappings and search keys. **Nothing it writes may be published.** `bundle-check` and `bundle-preview` work. `bundle` refuses a version 2 job with `E_UNSUPPORTED` and writes nothing, unless `--development` asks for a [held delivery](#development-delivery). Version 1 jobs, plans and deliveries are unchanged. An earlier release refuses a version 2 job with `E_PLAN`.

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

Every member above is required except `extra_columns`, which is `reject` by default. `format`, `columns` and the field rules are those of contract 1.0. The sections `lookups`, `quality`, `matching` and `comparison` are not implemented and are refused, so a policy is never partly applied.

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

### YAML subset

One document with a map at its root. Duplicate keys, anchors, aliases, tags and decimal numbers are refused. Nothing includes another file, runs an expression or reads the environment or the network.

| Limit | Value |
| --- | --- |
| Policy | 16 KiB |
| Nesting and nodes | 12 and 4096 |
| `derive` entries, steps of one entry | 16 and 8 |

## Commands

| Command | Result for a version 2 job |
| --- | --- |
| `bundle-check JOB` | Verify the job, its files, the policy and the input header. Prints `features: ["preview"]` |
| `bundle-preview JOB ROWS` | Print up to 20 candidates and rejects, marked `"evaluation":"sample"`. It says nothing about duplicates, coverage or changes |
| `bundle JOB` | Refuse with `E_UNSUPPORTED` |
| `bundle JOB --development` | Read the whole input and write a held delivery, or resume it. A version 1 job does not take this option |
| `bundle-status DIR` | As in contract 1.0 |

## Development delivery

It exists to build and test readers of contract 2.0 before the processing rules do. It is not a result of processing a period: it has no quality rules, deduplication, comparison or write plan.

- `quality.json` is always `{"status":"hold","reasons":["RULES_NOT_IMPLEMENTED"],"coverage","counts"}`.
- The only streams are `candidates` and `rejected`, with the records of contract 1.0 except that `keys` holds the derived names of the policy. There is no `ready` stream, so there is nothing for a consumer to apply.
- `summary.json` holds `run_id`, `mode`, `counts` and `streams`. `streams` names both streams even when one has no parts.
- `parts.jsonl`, the part paths, checksums, limits, durability, resume and exit codes are those of contract 1.0: exit 3 means rows were rejected.
- `manifest.json` holds `contract_version` `2.0`, `producer`, the identity, `mode`, `rules_version`, `baseline_id`, `baseline_revision`, `decisions_revision`, the digests of job, input, policy, baseline and decisions, `references` with `table`, `revision` and `sha256`, `completion` and the three index files.

A reader rejects another major version, a `completion` other than `complete` and a delivery whose `summary.json` does not name both streams. The baseline, decision and reference files are fingerprinted and not yet read. [The examples](../examples/store-processing) are one populated, one with rejected rows and one empty delivery.

## Refusals

A refused policy exits 2 and prints a code with the place in the policy, never a value from it or from the input.

| Code | Meaning |
| --- | --- |
| `E_POLICY_SYNTAX`, `E_POLICY_DUPLICATE_KEY`, `E_POLICY_ENCODING` | Not a YAML document of the subset above. Syntax codes name the line and column when known |
| `E_POLICY_UNKNOWN_FIELD`, `E_POLICY_REQUIRED`, `E_POLICY_TYPE`, `E_POLICY_VALUE`, `E_POLICY_COLUMNS` | The named member breaks the schema |
| `E_POLICY_UNKNOWN_SYMBOL`, `E_POLICY_CONFLICT` | An unknown field or step, or a derived name used twice |
| `E_POLICY_UNSUPPORTED`, `E_POLICY_VERSION` | A section or version that this executable does not implement |
| `E_POLICY_LIMIT` | Too many entries or steps |

[The policy tests](../tests/delivery_policy_test.py) hold the policy above and each refusal, and [the delivery tests](../tests/policy_delivery_test.py) read a development delivery.

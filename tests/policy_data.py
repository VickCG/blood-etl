"""Synthetic attempts for job version 2 and its YAML processing policy."""
from delivery_data import COLUMNS, Attempt, csv_bytes, sha256

SEARCH_STEPS = "[trim, nfc_latin, lower, collapse_whitespace]"

POLICY = """\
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
"""

COLUMN_BLOCK = "".join(f"  {field}: {source}\n" for field, source in COLUMNS.items())


def bound_file(attempt, name, data):
    (attempt.directory / "input" / name).write_bytes(data)
    return dict(path=f"input/{name}", bytes=len(data), sha256=sha256(data))


def build_policy_attempt(root, name, rows=(), **options):
    policy = options.pop("policy", POLICY)
    source = options.pop("source", None)
    input_name = options.pop("input_name", "stores.csv")
    attempt = Attempt(root, name)
    if isinstance(policy, str):
        policy = policy.encode()
    if source is None:
        source = csv_bytes(list(rows))
    job = dict(
        version=2, contract="2.0", mode="comparison", run_id=f"run-{name}",
        attempt_id="attempt-01", sequence=1, workspace_id="pilot", source_id="sample-tea-vn",
        snapshot_id=f"snapshot-{name}", directory=str(attempt.directory),
        evidence_prefix="fixture", coverage="complete", allow_empty=False,
        policy=bound_file(attempt, "policy.yaml", policy),
        input=bound_file(attempt, input_name, source),
        baseline=None, decisions=None, references=[])
    job.update(options)
    attempt.write_job(job)
    attempt.job = job
    return attempt

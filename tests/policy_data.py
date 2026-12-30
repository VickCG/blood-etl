"""Synthetic version 2 attempts and a reader of their deliveries, independent of the engine."""
from delivery_data import (COLUMNS, MAX_METADATA_BYTES, Attempt, check_listed_only,
                           checked_bytes, csv_bytes, parse, read_lines, read_streams, sha256)

MANDATORY_STREAMS = ["candidates", "rejected"]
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


def check_policy_identity(attempt, manifest):
    job = attempt.job
    assert manifest["contract_version"].split(".")[0] == "2", "unknown contract major"
    assert manifest["completion"] == "complete"
    assert manifest["job_sha256"] == sha256(attempt.job_path.read_bytes())
    assert manifest["input_sha256"] == job["input"]["sha256"]
    assert manifest["policy_sha256"] == job["policy"]["sha256"]
    for name in ("baseline", "decisions"):
        bound = job[name]
        assert manifest[f"{name}_sha256"] == (bound and bound["sha256"]), name
        assert manifest[f"{name}_revision"] == (bound and bound["revision"]), name
    expected = [{key: item[key] for key in ("table", "revision", "sha256")}
                for item in job["references"]]
    assert manifest["references"] == expected


def check_stream_totals(entries, summary):
    totals = {entry["stream"]: entry for entry in summary["streams"]}
    assert list(totals) == MANDATORY_STREAMS, ("mandatory streams differ", list(totals))
    for name, total in totals.items():
        listed = [entry for entry in entries if entry["stream"] == name]
        found = (len(listed), sum(entry["rows"] for entry in listed))
        assert (total["parts"], total["rows"]) == found, (name, total)
    assert all(entry["stream"] in totals for entry in entries), "an undeclared stream"


def read_policy_bundle(attempt):
    root = attempt.directory / "delivery"
    manifest_bytes = (root / "manifest.json").read_bytes()
    assert len(manifest_bytes) <= MAX_METADATA_BYTES
    manifest = parse(manifest_bytes)
    check_policy_identity(attempt, manifest)

    files = manifest["files"]
    index = checked_bytes(root, files["parts"])
    entries = read_lines(index) if index else []
    quality = parse(checked_bytes(root, files["quality"]))
    summary = parse(checked_bytes(root, files["summary"]))
    check_stream_totals(entries, summary)
    streams = read_streams(root, entries)
    check_listed_only(root, entries)

    counts = summary["counts"]
    assert counts["input"] == counts["valid"] + counts["rejected"] + counts["filtered"]
    assert len(streams["candidates"]) == counts["valid"]
    assert len(streams["rejected"]) == counts["rejected"]
    assert quality["status"] == "hold" and "RULES_NOT_IMPLEMENTED" in quality["reasons"]
    return dict(manifest=manifest, quality=quality, summary=summary, streams=streams)

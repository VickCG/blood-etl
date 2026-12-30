"""Synthetic delivery attempts and a reader of published bundles, independent of the engine."""
import csv
import hashlib
import io
import json
import subprocess
from pathlib import Path

COLUMNS = dict(sourceRecordId="store_code", countryCode="country", name="store_name",
               address="address", latitude="lat", longitude="lng")
HEADER = list(COLUMNS.values())
INGESTION_STREAMS = ["candidates", "rejected", "duplicates"]
STREAMS = [*INGESTION_STREAMS, "changes", "review"]
MAX_METADATA_BYTES = 65_536


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def mapping(**changes):
    plan = dict(version=1, rules_version="stores-1", format="csv", columns=dict(COLUMNS),
                extra_columns="reject", fold_accents=True)
    plan.update(changes)
    return plan


def store(code, name="Sample Tea", address="10 Example Street", **changes):
    row = dict(store_code=code, country="VN", store_name=name, address=address, lat="", lng="")
    row.update(changes)
    return row


def csv_bytes(rows, header=None):
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=header or HEADER, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue().encode()


def baseline_bytes(entries):
    lines = [json.dumps(dict(ref=ref, candidate=candidate), ensure_ascii=False)
             for ref, candidate in entries]
    return "".join(line + "\n" for line in lines).encode()


class Attempt:
    flags = ()

    def __init__(self, root, name):
        self.directory = Path(root) / name
        self.job_path = self.directory / "job.json"
        (self.directory / "input").mkdir(parents=True)

    def add_file(self, name, data):
        (self.directory / "input" / name).write_bytes(data)
        return dict(path=f"input/{name}", sha256=sha256(data))

    def write_job(self, job):
        self.job_path.write_text(json.dumps(job))


def build_attempt(root, name, source, **options):
    plan = options.pop("plan", None) or mapping()
    baseline = options.pop("baseline", None)
    attempt = Attempt(root, name)
    input_name = "stores.jsonl" if plan["format"] == "jsonl" else "stores.csv"
    job = dict(
        version=1, mode="comparison", run_id=f"run-{name}", attempt_id="attempt-01", sequence=1,
        workspace_id="pilot", source_id="sample-tea-vn", snapshot_id=f"snapshot-{name}",
        directory=str(attempt.directory),
        plan=attempt.add_file("plan.json", json.dumps(plan).encode()),
        input=attempt.add_file(input_name, source), evidence_prefix="fixture",
        coverage="complete", allow_empty=False, baseline=None, decisions=None,
        thresholds=dict(max_decline_percent=20, max_reject_percent=100, min_gps_percent=None))
    if baseline is not None:
        data = baseline_bytes(baseline)
        job["baseline"] = dict(id="baseline-1", **attempt.add_file("baseline.jsonl", data))
    job.update(options)
    attempt.write_job(job)
    attempt.job = job
    return attempt


def run_engine(binary, *arguments, prefix=()):
    command = [*prefix, str(binary), *map(str, arguments)]
    return subprocess.run(command, capture_output=True, timeout=300)


def publish(binary, attempt, code=0):
    process = run_engine(binary, "bundle", attempt.job_path, *attempt.flags)
    assert process.returncode == code, (process.returncode, process.stdout, process.stderr)
    return json.loads(process.stdout)


def refused(binary, attempt, code, exit_code=1):
    process = run_engine(binary, "bundle", attempt.job_path)
    assert process.returncode == exit_code, (process.returncode, process.stdout, process.stderr)
    assert process.stderr.startswith(code.encode() + b":"), (code, process.stderr)
    return process


def unique_members(pairs):
    names = [name for name, _ in pairs]
    assert len(names) == len(set(names)), ("duplicate member", names)
    return dict(pairs)


def parse(data):
    return json.loads(data.decode("utf-8"), object_pairs_hook=unique_members)


def checked_bytes(root, reference):
    data = (root / reference["path"]).read_bytes()
    assert len(data) == reference["bytes"], ("size differs", reference)
    assert sha256(data) == reference["sha256"], ("checksum differs", reference)
    return data


def read_lines(data):
    assert data.endswith(b"\n"), "a stream ends in a newline"
    lines = data[:-1].split(b"\n")
    assert all(line and len(line) < 1_048_576 for line in lines), "blank or oversized line"
    return [parse(line) for line in lines]


def read_streams(root, entries):
    streams = {name: [] for name in STREAMS}
    ordinals = {name: 0 for name in STREAMS}
    for entry in entries:
        name = entry["stream"]
        ordinals[name] += 1
        assert entry["ordinal"] == ordinals[name], ("ordinal gap", entry)
        assert entry["path"] == f"{name}/part-{ordinals[name]:06}.jsonl", ("bad path", entry)
        assert not (root / entry["path"]).is_symlink()
        records = read_lines(checked_bytes(root, entry))
        assert len(records) == entry["rows"], ("row count differs", entry)
        streams[name].extend(records)
    return streams


def check_listed_only(root, entries):
    expected = {entry["path"] for entry in entries}
    expected |= {"manifest.json", "parts.jsonl", "quality.json", "summary.json"}
    found = {path.relative_to(root).as_posix() for path in root.rglob("*") if path.is_file()}
    assert found == expected, ("unlisted or missing files", found ^ expected)


def read_bundle(attempt):
    root = attempt.directory / "delivery"
    manifest_bytes = (root / "manifest.json").read_bytes()
    assert len(manifest_bytes) <= MAX_METADATA_BYTES
    manifest = parse(manifest_bytes)
    assert manifest["contract_version"].split(".")[0] == "1"
    assert manifest["completion"] == "complete"
    assert manifest["job_sha256"] == sha256(attempt.job_path.read_bytes())
    assert manifest["input_sha256"] == attempt.job["input"]["sha256"]

    files = manifest["files"]
    index = checked_bytes(root, files["parts"])
    entries = read_lines(index) if index else []
    quality = parse(checked_bytes(root, files["quality"]))
    summary = parse(checked_bytes(root, files["summary"]))
    streams = read_streams(root, entries)
    check_listed_only(root, entries)

    counts = summary["counts"]
    assert counts["input"] == counts["valid"] + counts["rejected"] + counts["filtered"]
    assert len(streams["candidates"]) == counts["valid"]
    assert len(streams["rejected"]) == counts["rejected"]
    assert len(streams["duplicates"]) == summary["comparison"]["duplicate_members"]
    assert len(streams["review"]) == summary["comparison"]["review"]
    return dict(manifest=manifest, quality=quality, summary=summary, streams=streams)


def delivery_files(attempt):
    root = attempt.directory / "delivery"
    return {path.relative_to(root).as_posix(): path.read_bytes()
            for path in sorted(root.rglob("*")) if path.is_file()}
